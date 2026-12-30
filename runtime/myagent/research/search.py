"""`search_web` / `get_latest_news`: fetch, clean, pass through — with the URLs intact.

The researcher is the action layer of the contract: R0 verbs, no approval, no writes.
It validates the query (non-empty, bounded), asks the provider (from env seam — DDG
HTML for web, Bing news RSS for news by default), then enforces the contract's result
shape on every row: `url` must be http(s), titles/snippets are length-bounded,
`published` is the source's own date or None. Rows that cannot meet the shape are
dropped rather than repaired — a result without a real URL is not a result.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from urllib import parse as urlparse

from ..errors import ToolFailed
from .providers import SearchError, SearchProvider, SearchResult, _remaining, provider_from_env, search_budget

log = logging.getLogger("aura.search")

MAX_QUERY_CHARS = 400
MAX_TITLE_CHARS = 300
MAX_SNIPPET_CHARS = 500


def _shape(results: list[SearchResult]) -> list[dict]:
    rows: list[dict] = []
    for r in results:
        parts = urlparse.urlparse(r.url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            continue
        rows.append({"url": r.url,
                     "title": r.title[:MAX_TITLE_CHARS],
                     "snippet": (r.snippet or "")[:MAX_SNIPPET_CHARS],
                     "published": r.published})
    return rows


def _latin_variant(query: str) -> str | None:
    """v13.28 field fix: a Bangla-script query ("কিং মুভি শাহরুখ খান") gets
    near-empty results from DDG/Bing while Google transliterates and
    finds plenty. When the first attempt comes back empty or blocked,
    retry with just the Latin-script tokens ("King Shah Rukh Khan" —
    spoken Banglish usually carries the English names). A pure
    Bangla-script query has no Latin tokens and keeps its one attempt."""
    toks = re.findall(r"[A-Za-z0-9][A-Za-z0-9'.\-]*", query)
    variant = " ".join(toks).strip()
    if variant and variant.casefold() != query.casefold():
        return variant
    return None


def _norm_query(query: str) -> str:
    return " ".join(query.casefold().split())


def _query_tokens(query: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _norm_query(query)))


def _check_query(query: str) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ToolFailed("search query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise ToolFailed(f"search query longer than {MAX_QUERY_CHARS} characters")
    return query.strip()


@dataclass
class WebResearcher:
    provider: SearchProvider | None = None      # None → chosen lazily from env
    page_reader: object = None                  # callable(url)->{"text": …} (browser.read_page) — v13.26.9 enrichment
    # v13.26.29 — recent-search memory for the loop brake: field log
    # 2026-12-29 showed the model re-searching one question 5–8 times
    # (rows came back every time; it just never answered). Entries:
    # {ts, norm, tokens, news, result}. In-memory only, pruned hard.
    _recent: list = field(default_factory=list, repr=False, compare=False)
    _recent_lock: object = field(default_factory=threading.Lock, repr=False, compare=False)

    _RECENT_WINDOW_S = 240.0      # memory horizon for exact duplicates
    _LOOP_WINDOW_S = 120.0        # horizon for the near-duplicate brake note
    _LOOP_OVERLAP = 0.6           # token containment that counts as "same question"

    def _recent_prune(self, now: float) -> None:
        self._recent = [e for e in self._recent
                        if now - e["ts"] <= self._RECENT_WINDOW_S][-20:]

    def _recent_lookup(self, q: str, *, news: bool, now: float):
        """(exact_cached_or_None, similar_count, latest_similar_result_or_None).

        Exact normalized duplicate inside the window → the cached result
        (served without a new network search). Otherwise the count of
        similar recent searches feeds the brake: 1 similar → fresh rows
        + escalating note; 2+ similar → the caller serves the latest
        similar result from memory with a STOP note (v13.26.36 — field
        voice sessions reworded one question 6 times, ignoring the
        soft note each time while every retry cost ~5 s of network)."""
        norm = _norm_query(q)
        toks = _query_tokens(q)
        with self._recent_lock:
            self._recent_prune(now)
            similar = 0
            similar_result = None
            for e in reversed(self._recent):
                if e["news"] != news:
                    continue
                if e["norm"] == norm:
                    return e["result"], similar, similar_result
                if (now - e["ts"] <= self._LOOP_WINDOW_S and toks and e["tokens"]
                        and min(len(toks), len(e["tokens"])) >= 2):
                    overlap = len(toks & e["tokens"]) / min(len(toks), len(e["tokens"]))
                    if overlap >= self._LOOP_OVERLAP:
                        similar += 1
                        if similar_result is None:
                            similar_result = e["result"]
            return None, similar, similar_result

    def _recent_remember(self, q: str, *, news: bool, result: dict, now: float) -> None:
        stored = dict(result)
        stored["results"] = [dict(r) for r in result.get("results", [])]
        with self._recent_lock:
            self._recent.append({"ts": now, "norm": _norm_query(q),
                                 "tokens": _query_tokens(q), "news": news,
                                 "result": stored})
            self._recent_prune(now)

    def _prov(self) -> SearchProvider:
        if self.provider is None:
            self.provider = provider_from_env()
        return self.provider

    def _enrich_rows(self, rows: list[dict], prov) -> None:
        """v13.26.9 — snippets alone kept failing precise questions (field
        session 2026-12-27: exchange rate / share index / Bangla date all
        returned 10 rows yet the agent answered "couldn't find it"). Fetch
        the top result pages through the browser backend read_page and
        attach a short text excerpt per row — inside the same search
        budget, one dead page never kills the search, fixtures never fetch.
        v13.26.35: top FOUR, not two — a price question (field
        2026-12-30) put the figure on result pages 3-4 while only the
        top two were read, and the honest summarizer answered "not in
        the results"."""
        if self.page_reader is None or not rows or prov.name == "fixture":
            return
        for row in rows[:4]:
            try:
                _remaining(6.0)
            except SearchError:
                break                    # budget spent — snippets must do
            try:
                data = self.page_reader(row["url"])  # type: ignore[operator]
            except Exception as exc:  # noqa: BLE001 — excerpt is an aid, never a gate
                log.warning("page excerpt failed url=%s error=%s",
                            row["url"][:80], exc)
                continue
            text = " ".join(str((data or {}).get("text") or "").split())
            if text:
                row["excerpt"] = text[:3000]

    def _run(self, query: str, *, news: bool, max_results: int) -> dict:
        q = _check_query(query)
        limit = max(1, min(int(max_results), 20))
        prov = self._prov()
        # v13.26.29 loop brake, part 1: an exact-repeat search inside the
        # window is served from memory — no new network call — with a firm
        # note. (Fixtures never cache: tests must see fresh behaviour.)
        similar = 0
        if prov.name != "fixture":
            cached, similar, similar_result = self._recent_lookup(q, news=news, now=time.time())
            if cached is not None:
                served = dict(cached)
                served["results"] = [dict(r) for r in cached.get("results", [])]
                served["note"] = ("DUPLICATE SEARCH — you already searched exactly "
                                  "this moments ago and got these results. Answer "
                                  "from them now; do not search again.")
                log.info("search duplicate-served news=%s provider=%s query=%r",
                         news, prov.name, q[:80])
                return served
            if similar >= 2 and similar_result is not None:
                # v13.26.36 escalation: the soft LOOP BRAKE note was
                # ignored by voice models 6 times in one field session
                # (reworded queries, ~5 s network each). At 2+ similar
                # searches the latest similar result is served from
                # memory instead of searching again.
                served = dict(similar_result)
                served["results"] = [dict(r) for r in similar_result.get("results", [])]
                served["note"] = (f"DUPLICATE SEARCH — STOP SEARCHING: a similar "
                                  f"question was already searched {similar} time(s) "
                                  "in the last two minutes and rewording the query "
                                  "keeps returning the same pages. Answer from these "
                                  "results now; do not search again.")
                log.warning("search loop-stopped news=%s similar=%d query=%r",
                            news, similar, q[:80])
                return served
        # v13.4 field fix (runtime.log 2026-12-24): the whole search runs inside
        # ONE shared budget (60 s web, 45 s news) so it always finishes — with
        # results or with an honest, named reason — long before the host's own
        # deadline. A hanging search used to surface as a bare E_TIMEOUT that
        # the user read as "internet search is broken".
        searched_as = q
        try:
            with search_budget(45.0 if news else 60.0):
                # v13.28 retry ladder: the original query first; on empty or
                # blocked, the Latin-token variant (see _latin_variant) gets
                # its own attempt inside the SAME budget before the search is
                # allowed to fail honestly.
                attempts = [q]
                variant = _latin_variant(q)
                if variant:
                    attempts.append(variant)
                rows = []
                errors: list[str] = []
                for attempt_q in attempts:
                    try:
                        raw = prov.search(attempt_q, news=news, max_results=limit)
                    except SearchError as exc:
                        errors.append(f"{attempt_q!r}: {exc}")
                        continue
                    got = _shape(raw)
                    if got:
                        rows = got
                        searched_as = attempt_q
                        break
                if not rows and errors:
                    raise SearchError("; ".join(errors))
                self._enrich_rows(rows, prov)
        except SearchError as exc:
            # v13.26.7: the field logs used to show only "tool search_web
            # ok ms=…" — a search could fail for a week with nothing saying
            # why. Provider, query and reason now land in the session log.
            log.warning("search failed news=%s provider=%s query=%r error=%s",
                        news, prov.name, q[:80], exc)
            raise ToolFailed(f"live search unavailable: {exc}") from exc
        # v13.26.35: titles join the log line (public web titles, bounded)
        # — "rows=8" alone could not say WHICH pages came back when a
        # precise answer was missing from them (field 2026-12-30).
        log.info("search news=%s provider=%s rows=%d excerpts=%d live=%s query=%r titles=%r",
                 news, prov.name, len(rows),
                 sum(1 for r in rows if r.get("excerpt")),
                 prov.name != "fixture", q[:80],
                 [r["title"][:60] for r in rows[:4]])
        result = {"query": q, "provider": prov.name, "checked_at": time.time(),
                  "live": prov.name != "fixture", "results": rows}
        if searched_as != q:
            result["searched_as"] = searched_as
        if not rows and prov.name != "fixture":
            # an honestly-empty live search: say so in the result itself so
            # the planner stops re-searching the same question in a loop
            result["note"] = ("live search found no results for this query "
                              "(every provider answered, none had rows)")
        elif similar and rows:
            # v13.26.29 loop brake, part 2: fresh rows, but the model is
            # told the count and ordered to stop (field log: 5–8 reworded
            # searches for one question before any answer).
            result["note"] = (f"SEARCH LOOP BRAKE — you have already searched "
                              f"similar questions {similar} time(s) in the last "
                              f"two minutes. Stop searching and answer from the "
                              f"results you have; search at most once more if one "
                              f"specific fact is still missing.")
            log.warning("search loop brake news=%s similar=%d query=%r",
                        news, similar, q[:80])
        # v11.0 — the OpenRouter provider's own answer (bounded), when it gave one.
        # Additive only: the contract's pinned keys are all still present.
        summary = getattr(prov, "last_summary", None)
        if isinstance(summary, str) and summary.strip():
            result["summary"] = summary
        if prov.name != "fixture":
            # remembered LAST so a duplicate-served copy carries everything
            self._recent_remember(q, news=news, result=result, now=time.time())
        return result

    def search_web(self, query: str, *, max_results: int = 8) -> dict:
        return self._run(query, news=False, max_results=max_results)

    def get_latest_news(self, query: str, *, max_results: int = 8) -> dict:
        return self._run(query, news=True, max_results=max_results)
