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
import time
from dataclasses import dataclass
from urllib import parse as urlparse

from ..errors import ToolFailed
from .providers import SearchError, SearchProvider, SearchResult, provider_from_env, search_budget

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


def _check_query(query: str) -> str:
    if not isinstance(query, str) or not query.strip():
        raise ToolFailed("search query must be a non-empty string")
    if len(query) > MAX_QUERY_CHARS:
        raise ToolFailed(f"search query longer than {MAX_QUERY_CHARS} characters")
    return query.strip()


@dataclass
class WebResearcher:
    provider: SearchProvider | None = None      # None → chosen lazily from env

    def _prov(self) -> SearchProvider:
        if self.provider is None:
            self.provider = provider_from_env()
        return self.provider

    def _run(self, query: str, *, news: bool, max_results: int) -> dict:
        q = _check_query(query)
        limit = max(1, min(int(max_results), 20))
        prov = self._prov()
        # v13.4 field fix (runtime.log 2026-12-24): the whole search runs inside
        # ONE shared budget (60 s web, 45 s news) so it always finishes — with
        # results or with an honest, named reason — long before the host's own
        # deadline. A hanging search used to surface as a bare E_TIMEOUT that
        # the user read as "internet search is broken".
        try:
            with search_budget(45.0 if news else 60.0):
                raw = prov.search(q, news=news, max_results=limit)
        except SearchError as exc:
            # v13.26.7: the field logs used to show only "tool search_web
            # ok ms=…" — a search could fail for a week with nothing saying
            # why. Provider, query and reason now land in the session log.
            log.warning("search failed news=%s provider=%s query=%r error=%s",
                        news, prov.name, q[:80], exc)
            raise ToolFailed(f"live search unavailable: {exc}") from exc
        rows = _shape(raw)
        log.info("search news=%s provider=%s rows=%d live=%s query=%r",
                 news, prov.name, len(rows), prov.name != "fixture", q[:80])
        result = {"query": q, "provider": prov.name, "checked_at": time.time(),
                  "live": prov.name != "fixture", "results": rows}
        if not rows and prov.name != "fixture":
            # an honestly-empty live search: say so in the result itself so
            # the planner stops re-searching the same question in a loop
            result["note"] = ("live search found no results for this query "
                              "(every provider answered, none had rows)")
        # v11.0 — the OpenRouter provider's own answer (bounded), when it gave one.
        # Additive only: the contract's pinned keys are all still present.
        summary = getattr(prov, "last_summary", None)
        if isinstance(summary, str) and summary.strip():
            result["summary"] = summary
        return result

    def search_web(self, query: str, *, max_results: int = 8) -> dict:
        return self._run(query, news=False, max_results=max_results)

    def get_latest_news(self, query: str, *, max_results: int = 8) -> dict:
        return self._run(query, news=True, max_results=max_results)
