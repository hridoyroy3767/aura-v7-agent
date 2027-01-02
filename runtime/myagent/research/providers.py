"""Where results come from: keyless-by-default live providers behind one interface.

`SearchProvider` is the seam: DuckDuckGo's HTML endpoint serves `search_web` with no
key and no account (privacy rule — the default must not require handing user queries
to a keyed account), Bing's news RSS serves `get_latest_news` with real `pubDate`
timestamps. A provider never invents a row: what the parser extracts is what comes
back. `AURA_RESEARCH_FIXTURE` points at a recorded page for tests and offline demos —
results from it are marked `live: false`.

Network failures raise `SearchError` (transport/HTTP/parse), which the executor turns
into `E_TOOL_FAILED` with the same message — never into an empty "no results".
"""
from __future__ import annotations

import base64
import html as html_mod
import os
import re
import time
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib import parse as urlparse


class SearchError(Exception):
    """A provider could not produce results — said out loud, never swallowed."""


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str
    snippet: str
    published: str | None = None      # ISO date when the source states one, else None


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]: ...


_TIMEOUT = 18.0
# v13.26.7: no User-Agent lives here — net.https_open sends the one real
# browser UA for the whole runtime. The bot-named UA that used to sit here
# (and in net.py) is what got DDG/Bing to serve challenge pages.

# ── v13.4 field fix (runtime.log 2026-12-24) ─────────────────────────────────
# The user's log shows a UserCommand dying at exactly 90.0s (E_TIMEOUT) while a
# live search was running: the OpenRouter provider allowed a 120 s timeout PER
# REQUEST and tried up to 2 models × 2 shapes, then fell back to DDG's 18 s ×
# 2 endpoints × 2 attempts — minutes of worst-case hang on a slow network. The
# user heard that as "internet search does not work / network problem". A whole
# search now runs inside ONE time budget and fails honestly when it is spent.
_BUDGET_S = 60.0
_deadline: float | None = None          # monotonic deadline while a search runs


class _BudgetExhausted(Exception):
    """Internal: the shared search deadline is spent."""


def search_budget(seconds: float):
    """Context manager: everything inside shares one monotonic deadline."""
    return _Budget(seconds)


class _Budget:
    def __init__(self, seconds: float):
        self.seconds = max(2.0, float(seconds))
        self._prev: float | None = None

    def __enter__(self):
        global _deadline
        self._prev = _deadline
        _deadline = time.monotonic() + self.seconds
        return self

    def __exit__(self, *exc):
        global _deadline
        _deadline = self._prev
        return False


def _remaining(default: float) -> float:
    """Seconds this request may take: its own cap, but never past the budget."""
    if _deadline is None:
        return default
    left = _deadline - time.monotonic()
    if left <= 0.5:
        raise SearchError("the search ran out of its time budget "
                          "(slow or blocked network — try again, or check the "
                          "connection with Settings → Diagnostics)")
    return min(default, left)


def _fetch(url: str) -> bytes:
    try:
        from ..net import https_open
        return https_open(url, _remaining(_TIMEOUT))
    except SearchError:
        raise
    except Exception as exc:  # noqa: BLE001 — any transport failure, honestly named
        from ..net import classify_network_error
        raise SearchError(f"search request failed: {classify_network_error(exc)}") from exc


def _fetch_resilient(url: str, *, attempts: int = 2) -> bytes:
    """One network blip must not dead-end a tool call — retry before giving up.

    The retry only happens while the shared search budget still has room — a
    blip must never turn into a second full hang."""
    last: SearchError | None = None
    for attempt in range(max(1, attempts)):
        try:
            return _fetch(url)
        except SearchError as exc:
            last = exc
            if attempt + 1 < attempts:
                if _deadline is not None and _deadline - time.monotonic() < 3.0:
                    break                    # no room left for an honest retry
                time.sleep(0.4)
    raise last if last else SearchError("search request failed")


def _unwrap_bing(raw: str) -> str:
    """Bing result links are redirectors: /ck/a?…&u=a1<base64url-target> and
    news apiclick.aspx?…&url=<percent-encoded target>. Field logs: excerpt
    fetches hit the redirector itself and died 500/403 while the real article
    sat inside the URL (v13.26.46). Unwrap to the target; undecodable stays."""
    if "bing.com/ck/a" not in raw and "apiclick.aspx" not in raw:
        return raw
    qs = urlparse.parse_qs(urlparse.urlparse(raw).query)
    target = (qs.get("url") or qs.get("u") or [""])[0]
    if target.startswith(("http://", "https://")):
        return target
    token = target[2:] if target.startswith("a1") else target
    if token:
        try:
            decoded = base64.urlsafe_b64decode(
                token + "=" * (-len(token) % 4)).decode("utf-8", "replace")
            if decoded.startswith(("http://", "https://")):
                return decoded
        except Exception:  # noqa: BLE001 — undecodable: honest bing URL downstream
            pass
    return raw


def _clean_url(raw: str, base: str = "https://duckduckgo.com/") -> str | None:
    """Accept http(s) only; unwrap DDG/Bing redirect wrappers; drop everything else."""
    raw = html_mod.unescape(raw.strip())
    if raw.startswith("//"):
        raw = "https:" + raw
    elif raw.startswith("/"):
        raw = urlparse.urljoin(base, raw)
    if "duckduckgo.com/l/" in raw:
        qs = urlparse.urlparse(raw).query
        target = urlparse.parse_qs(qs).get("uddg", [""])[0]
        raw = target
    else:
        raw = _unwrap_bing(raw)
    if not raw:
        return None
    parts = urlparse.urlparse(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return raw


_BLOCKED_MARKERS = ("anomaly", "captcha", "unusual traffic", "are you a robot",
                    "verify you are human", "bots use duckduckgo", "detected unusual",
                    # v13.26.7: Bing's current challenge wording + widget hosts
                    "solve the challenge", "one last step", "h-captcha", "hcaptcha",
                    "turnstile", "challenges.cloudflare", "automated queries",
                    "unusual traffic from your network", "security check",
                    "bot protection", "please verify you are")


def _looks_blocked(page: bytes) -> bool:
    """v13.26.5 — search endpoints increasingly answer bots with a 200
    challenge page that parses to zero rows. Zero rows then looked like
    "the index has nothing", and the user heard "search is broken". A
    challenge page is a provider FAILURE: say so, and let the next source
    (or the race) answer instead."""
    head = page[:6000].decode("utf-8", errors="replace").lower()
    return any(m in head for m in _BLOCKED_MARKERS)


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return " ".join(html_mod.unescape(text).split())


# ── DuckDuckGo HTML endpoint (web) ────────────────────────────────────────────
_RESULT_SNIPPET = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', re.S)
_ANY_SNIPPET = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)


def parse_duckduckgo_html(page: bytes) -> list[SearchResult]:
    text = page.decode("utf-8", errors="replace")
    # v13.26.7: scan <a> tags like the lite parser — the old regex required
    # class="result__a" BEFORE href in the tag, so any layout that reorders
    # attributes parsed to a silent zero rows.
    titles: list[tuple[str, str]] = []
    for attrs, inner in _A_TAG.findall(text):
        if "result__a" not in attrs:
            continue
        m = re.search(r'href="([^"]+)"', attrs)
        if not m:
            continue
        titles.append((m.group(1), _strip_tags(inner)))
    snippets = [_strip_tags(s) for s in _RESULT_SNIPPET.findall(text)]
    if not snippets:  # some layouts use <span class="result__snippet">
        snippets = [_strip_tags(s) for s in _ANY_SNIPPET.findall(text)]
    out: list[SearchResult] = []
    for i, (raw_url, title) in enumerate(titles):
        url = _clean_url(raw_url)
        if url is None or not title:
            continue
        out.append(SearchResult(url=url, title=title,
                                snippet=snippets[i][:500] if i < len(snippets) else "",
                                published=None))
    return out


_A_TAG = re.compile(r'<a\s+([^>]*?)>(.*?)</a>', re.S)
_SNIPPET_TD = re.compile(r'class="result-snippet"[^>]*>(.*?)</td>', re.S)


def parse_duckduckgo_lite(page: bytes) -> list[SearchResult]:
    """The lite endpoint is a second, differently rendered copy of the same index.

    It is the fallback when html.duckduckgo.com is unreachable or serves a
    challenge page with no `result__a` markup to parse."""
    text = page.decode("utf-8", errors="replace")
    links: list[tuple[str, str]] = []
    for attrs, inner in _A_TAG.findall(text):
        if 'class="result-link"' not in attrs:
            continue
        m = re.search(r'href="([^"]+)"', attrs)
        if not m:
            continue
        links.append((m.group(1), _strip_tags(inner)))
    snippets = [_strip_tags(s) for s in _SNIPPET_TD.findall(text)]
    out: list[SearchResult] = []
    for i, (raw_url, title) in enumerate(links):
        url = _clean_url(raw_url)
        if url is None or not title:
            continue
        out.append(SearchResult(url=url, title=title,
                                snippet=snippets[i][:500] if i < len(snippets) else "",
                                published=None))
    return out


class DuckDuckGoProvider:
    """Keyless web search. HTML endpoint, parsed — no API key, no account."""

    name = "duckduckgo-html"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if news:
            raise SearchError("DuckDuckGoProvider does not serve news; use the RSS provider")
        q = urlparse.urlencode({"q": query})
        errors: list[str] = []
        fetched_any = False
        blocked = False
        for endpoint, parse in (
            ("https://html.duckduckgo.com/html/?", parse_duckduckgo_html),
            ("https://lite.duckduckgo.com/lite/?", parse_duckduckgo_lite),
        ):
            try:
                page = _fetch_resilient(endpoint + q)
            except SearchError as exc:
                errors.append(str(exc))
                continue
            fetched_any = True
            if _looks_blocked(page):  # v13.26.5: challenge page != no results
                blocked = True
                errors.append("bot-challenge page (no results)")
                continue
            results = parse(page)
            if results:
                return results[:max_results]
        if fetched_any and not blocked:  # the index answered; genuinely nothing
            return []
        if blocked:
            raise SearchError("search engines are blocking automated requests "
                              "right now (bot challenge): " + "; ".join(errors))
        raise SearchError("all search endpoints failed: " + "; ".join(errors))


# ── Bing web HTML (web) ─────────────────────────────────────────────────────
# v13.26.5: DDG alone was a single point of failure — one operator, one
# bot wall. Bing's HTML results page is an independent index with no key;
# the keyless default now RACES DuckDuckGo against Bing (see _Default).
_BING_START = re.compile(r'<li[^>]*\bclass="[^"]*\bb_algo\b[^"]*"[^>]*>', re.S)
_BING_TITLE = re.compile(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_BING_SNIP = re.compile(r"<p[^>]*>(.*?)</p>", re.S)
_BING_RESULTS_REGION = re.compile(r'<ol[^>]*\bid="b_results"[^>]*>(.*?)</ol>', re.S)


def parse_bing_html(page: bytes) -> list[SearchResult]:
    text = page.decode("utf-8", errors="replace")
    out: list[SearchResult] = []

    def _row(block: str) -> SearchResult | None:
        m = _BING_TITLE.search(block)
        if not m:
            return None
        url = _clean_url(m.group(1), base="https://www.bing.com/")
        title = _strip_tags(m.group(2))
        if url is None or not title:
            return None
        sn = _BING_SNIP.search(block, m.end())
        return SearchResult(
            url=url, title=title,
            snippet=_strip_tags(sn.group(1))[:500] if sn else "",
            published=None)

    # Primary (v13.26.46): slice per b_algo block START. The old regex
    # demanded class="b_algo" EXACTLY and a non-greedy </li> end — when
    # Bing added classes (b_algo b_nWSCEa …) it matched nothing and the
    # loose any-<h2> fallback harvested page modules instead: field log
    # 2027-01-01 "Bitcoin price update" returned Google Help / ChatGPT
    # titles. Start-slicing tolerates extra classes AND nested <li>.
    starts = [m.start() for m in _BING_START.finditer(text)]
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else min(len(text), start + 12000)
        row = _row(text[start:end])
        if row is not None:
            out.append(row)
    if out:
        return out
    # Secondary: <h2> results scoped to the results list itself (never the
    # whole page — modules/sidebars carry <h2>s that are not results).
    # v13.26.47: NO whole-page fallback any more. Field log 2027-01-02: when
    # Bing served HP a degraded page without the results list, the fallback
    # harvested module headings — "bitcoin price" answered with TLauncher /
    # File Explorer titles. No region = no rows; the race then honestly
    # falls to Mojeek/Wikipedia/DDG instead of winning with junk.
    region_m = _BING_RESULTS_REGION.search(text)
    if region_m is None:
        return out
    region = region_m.group(1)
    for tm in _BING_TITLE.finditer(region):
        url = _clean_url(tm.group(1), base="https://www.bing.com/")
        title = _strip_tags(tm.group(2))
        if url is None or not title:
            continue
        sn = _BING_SNIP.search(region, tm.end(), tm.end() + 1500)
        out.append(SearchResult(
            url=url, title=title,
            snippet=_strip_tags(sn.group(1))[:500] if sn else "",
            published=None))
    return out


class BingWebProvider:
    """Keyless Bing web search — the independent second keyless index."""

    name = "bing-html"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if news:
            raise SearchError("BingWebProvider does not serve news; use the RSS provider")
        url = "https://www.bing.com/search?" + urlparse.urlencode(
            {"q": query, "count": max_results})
        page = _fetch_resilient(url)
        if _looks_blocked(page):
            raise SearchError("bing served a bot-challenge page (no results)")
        rows = parse_bing_html(page)
        if not rows:
            # v13.26.7: a real zero-result Bing page says so ("There are no
            # results for ..."); a bot wall / consent page has neither
            # b_algo nor that sentence and used to parse to a silent [] the
            # planner then looped on. Name it as the failure it is.
            low = page.decode("utf-8", errors="replace").lower()
            if "b_algo" not in low and "no results" not in low and "did not match" not in low:
                raise SearchError("bing returned a page with no parseable results "
                                  "(possible bot wall or layout change)")
        return rows[:max_results]


# ── Mojeek web HTML (v13.28) ────────────────────────────────────────────────
# DDG and Bing both bot-wall home IPs often enough that two indexes were
# still one bad afternoon from "search found nothing" (field report
# 2026-12-29: a just-released movie the user could find on Google in
# seconds came back "no information"). Mojeek is a third, independent
# index with a notably bot-tolerant HTML page. The parser is defensive
# (anchor + following paragraph snippet required) — a markup change on
# their side degrades to "no rows from Mojeek", never to garbage rows.
_MOJEK_ANCHOR = re.compile(r'<a[^>]+href="(?P<url>https?://[^"]+)"[^>]*>(?P<title>.*?)</a>', re.S)
_MOJEK_SNIP = re.compile(r"<p[^>]*>(.*?)</p>", re.S)


def parse_mojeek_html(page: bytes) -> list[SearchResult]:
    text = page.decode("utf-8", errors="replace")
    out: list[SearchResult] = []
    seen: set[str] = set()
    for m in _MOJEK_ANCHOR.finditer(text):
        url = _clean_url(m.group("url"), base="https://www.mojeek.com/")
        title = _strip_tags(m.group("title"))
        if url is None or len(title) < 3 or url in seen:
            continue
        if "mojeek.com" in urlparse.urlparse(url).netloc:
            continue
        sn = _MOJEK_SNIP.search(text, m.end(), m.end() + 800)
        if not sn:
            continue
        snippet = _strip_tags(sn.group(1))
        if len(snippet) < 12:
            continue
        seen.add(url)
        out.append(SearchResult(url=url, title=title[:300],
                                snippet=snippet[:500], published=None))
    return out


class MojeekProvider:
    """Keyless Mojeek search — the third independent web index."""

    name = "mojeek"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if news:
            raise SearchError("MojeekProvider does not serve news; use the RSS provider")
        url = "https://www.mojeek.com/search?" + urlparse.urlencode({"q": query})
        page = _fetch_resilient(url)
        if _looks_blocked(page):
            raise SearchError("mojeek served a bot-challenge page (no results)")
        rows = parse_mojeek_html(page)
        if not rows:
            low = page.decode("utf-8", errors="replace").lower()
            if "no results" in low or "did not match" in low:
                return []      # Mojeek honestly answering "nothing"
            raise SearchError("mojeek returned no parseable results "
                              "(possible bot wall or layout change)")
        return rows[:max_results]


# ── Wikipedia OpenSearch (v13.28) ───────────────────────────────────────────
# Structured JSON, no markup to break, and exactly right for the factual
# questions the field report failed on (a just-released film, a person, a
# place). Bengali-script queries go to bn.wikipedia first, else en.
def _has_bengali_script(text: str) -> bool:
    return any("\u0980" <= ch <= "\u09ff" for ch in text)


def parse_wikipedia_opensearch(page: bytes) -> list[SearchResult]:
    import json as _json
    try:
        data = _json.loads(page.decode("utf-8", errors="replace"))
    except Exception as exc:  # noqa: BLE001
        raise SearchError(f"wikipedia answer is not JSON: {exc}") from exc
    if not (isinstance(data, list) and len(data) == 4):
        raise SearchError("wikipedia answer has an unexpected shape")
    _term, titles, descs, urls = data
    out: list[SearchResult] = []
    for title, desc, url in zip(titles or [], descs or [], urls or []):
        title = str(title or "").strip()
        url = str(url or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        out.append(SearchResult(url=url, title=title[:300],
                                snippet=str(desc or "").strip()[:500],
                                published=None))
    return out


class WikipediaProvider:
    """Keyless Wikipedia OpenSearch — factual questions' reliable floor."""

    name = "wikipedia"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if news:
            raise SearchError("WikipediaProvider does not serve news; use the RSS provider")
        hosts = (("bn.wikipedia.org", "en.wikipedia.org") if _has_bengali_script(query)
                 else ("en.wikipedia.org", "bn.wikipedia.org"))
        errors: list[str] = []
        for host in hosts:
            url = f"https://{host}/w/api.php?" + urlparse.urlencode({
                "action": "opensearch", "search": query,
                "limit": max_results, "namespace": 0, "format": "json"})
            try:
                page = _fetch_resilient(url)
            except SearchError as exc:
                errors.append(f"{host}: {exc}")
                continue
            rows = parse_wikipedia_opensearch(page)
            if rows:
                return rows[:max_results]
        if errors and len(errors) == len(hosts):
            raise SearchError("wikipedia failed: " + "; ".join(errors))
        return []


# ── Bing news RSS (news) ─────────────────────────────────────────────────────
def parse_bing_news_rss(page: bytes) -> list[SearchResult]:
    try:
        root = ET.fromstring(page)  # noqa: S314 — our own https endpoint's RSS
    except ET.ParseError as exc:
        raise SearchError(f"news feed is not parseable XML: {exc}") from exc
    out: list[SearchResult] = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        url = _clean_url(link)
        if url is None or not title:
            continue
        published: str | None = None
        raw_date = (item.findtext("pubDate") or "").strip()
        if raw_date:
            try:
                published = parsedate_to_datetime(raw_date).date().isoformat()
            except (TypeError, ValueError):
                published = None
        out.append(SearchResult(url=url, title=title,
                                snippet=_strip_tags(item.findtext("description") or "")[:500],
                                published=published))
    return out


class BingNewsProvider:
    """Live news with real timestamps — RSS, so stdlib parses it."""

    name = "bing-news-rss"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        url = "https://www.bing.com/news/search?" + urlparse.urlencode({"q": query,
                                                                        "format": "RSS"})
        return parse_bing_news_rss(_fetch_resilient(url))[:max_results]


# ── OpenRouter web research (v11.0) ──────────────────────────────────────────
# The user's direction (2026-12-24): "Tavily recharch er jaygay openrouter er API
# boasate cai mane internet recharch ta openrouter samlabe" — internet research
# must run through OpenRouter's API. Their key already reaches this process as
# the OPENROUTER_API_KEY env (sidecar.rs → keyring), so no new plumbing is
# needed: this provider asks OpenRouter to run a REAL web search and turns the
# standardized `url_citation` annotations into contract-shaped rows. Nothing is
# invented: url, title and content all come from OpenRouter's own reply, and
# the model's answer rides along as the summary.
#
# Request shapes (OpenRouter docs, fetched 2026-12-24):
#   1. current  — tools: [{"type": "openrouter:web_search", "parameters": {...}}]
#   2. fallback — plugins: [{"id": "web", "max_results": N}]  (deprecated but
#      still documented and working; deterministic — exactly one search)
# A model without tool calling answers 400/404/422 to (1), so we retry (2) —
# and if the user's configured model cannot do either, "openrouter/auto" can.

_OPENROUTER_BASE = "https://openrouter.ai/api/v1"
_OPENROUTER_DEFAULT_MODEL = "openrouter/auto"
_MAX_SUMMARY_CHARS = 1200
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


class _Retryable(Exception):
    """This request shape was refused by this model — try the next shape/model."""


class OpenRouterProvider:
    """Internet research through the user's OpenRouter key."""

    name = "openrouter"

    def __init__(self, api_key: str | None = None, *, endpoint: str | None = None,
                 model: str | None = None, timeout: float | None = None):
        from ..providers.router import provider_config, config_timeout
        cfg = provider_config()
        section = cfg.get("openrouter") if isinstance(cfg.get("openrouter"), dict) else {}
        self.api_key = (api_key if api_key is not None
                        else os.environ.get("OPENROUTER_API_KEY") or "").strip()
        self.endpoint = (endpoint if endpoint is not None
                         else str(section.get("endpoint") or _OPENROUTER_BASE)).strip().rstrip("/")
        configured = (model if model is not None else str(section.get("modelId") or "")).strip()
        self.configured_model = configured
        self.timeout = timeout if timeout is not None else config_timeout(120.0)
        self.last_summary: str | None = None

    # one HTTP round trip; parses choices[0].message
    def _request(self, model: str, prompt: str, max_results: int, *, use_tool: bool) -> dict:
        from ..net import https_post_json
        body: dict = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 800,
        }
        if use_tool:
            body["tools"] = [{"type": "openrouter:web_search",
                              "parameters": {"max_results": max_results}}]
        else:
            body["plugins"] = [{"id": "web", "max_results": max_results}]
        headers = {"authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        # v13.4 field fix: this was the 120 s per-request hang that ate the
        # whole dispatch. One request may take 25 s at most — and never more
        # than what is left of the shared search budget (an honest SearchError
        # names the spent budget instead of hanging).
        try:
            per_request = _remaining(min(self.timeout, 15.0))
        except SearchError:
            raise
        try:
            data = https_post_json(f"{self.endpoint}/chat/completions", headers, body, per_request)
        except urllib.error.HTTPError as exc:
            code = getattr(exc, "code", 0)
            if code in (400, 404, 422):
                raise _Retryable(f"model refused the request shape (HTTP {code})") from exc
            if code in (401, 403):
                raise SearchError(f"OpenRouter rejected the API key (HTTP {code})") from exc
            raise SearchError(f"OpenRouter returned HTTP {code}") from exc
        except Exception as exc:  # noqa: BLE001 — named honestly, never swallowed
            from ..net import classify_network_error
            raise SearchError(f"OpenRouter request failed: {classify_network_error(exc)}") from exc
        choices = data.get("choices") or []
        message = (choices[0] or {}).get("message") or {} if choices else {}
        if not isinstance(message, dict):
            raise SearchError("OpenRouter returned an unreadable answer")
        return message

    @staticmethod
    def _rows_from_message(message: dict, max_results: int) -> list[SearchResult]:
        rows: list[SearchResult] = []
        for ann in message.get("annotations") or []:
            if not isinstance(ann, dict) or ann.get("type") != "url_citation":
                continue
            cite = ann.get("url_citation") or {}
            url = str(cite.get("url") or "").strip()
            title = str(cite.get("title") or "").strip()
            snippet = str(cite.get("content") or "").strip()
            if not url.startswith(("http://", "https://")) or not title:
                continue
            rows.append(SearchResult(url=url, title=title, snippet=snippet[:500], published=None))
        if not rows:
            # no structured citations — the answer may still cite inline markdown
            text = str(message.get("content") or "")
            for title, url in _MD_LINK.findall(text):
                if len(rows) >= max_results:
                    break
                rows.append(SearchResult(url=url, title=title.strip(), snippet="", published=None))
        return rows[:max_results]

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if not self.api_key:
            raise SearchError("OpenRouter API key is not set (Settings → Providers → OpenRouter)")
        self.last_summary = None
        if news:
            prompt = (f"Search the recent news and answer this with cited sources, in the same language as the query: {query}")
        else:
            prompt = (f"Search the web and answer this question with cited sources, in the same language as the question: {query}")
        models: list[str] = []
        if self.configured_model:
            models.append(self.configured_model)
        if _OPENROUTER_DEFAULT_MODEL not in models:
            models.append(_OPENROUTER_DEFAULT_MODEL)
        for model in models:
            for use_tool in (True, False):
                try:
                    message = self._request(model, prompt, max_results, use_tool=use_tool)
                except _Retryable:
                    continue
                rows = self._rows_from_message(message, max_results)
                text = str(message.get("content") or "").strip()
                if text:
                    self.last_summary = text[:_MAX_SUMMARY_CHARS]
                if rows or text:
                    return rows
        raise SearchError("OpenRouter web search produced no usable answer")


def _openrouter_phase_seconds() -> float:
    """v13.26.5 — how long OpenRouter may burn before the keyless fallback
    must still get its honest chance inside the shared budget. The ladder
    is 2 models x 2 shapes; uncapped it could eat the whole 60s and leave
    the fallback nothing — the user just heard a long hang. Reserve >=12s
    for the fallback; under 8s of phase, skip OpenRouter entirely."""
    if _deadline is None:
        return 35.0
    phase = min(35.0, (_deadline - time.monotonic()) - 12.0)
    return phase if phase >= 8.0 else 0.0


class _OpenRouterThenDefault:
    """OpenRouter first (the user's explicit choice, v11.0), the keyless DDG/Bing
    pair as the honest safety net — a bad key or a network blip must never take
    away the search that already worked (zero capability loss). The provider
    name always says who actually answered."""

    name = "openrouter"

    def __init__(self, primary: OpenRouterProvider, fallback: "_Default"):
        self.primary = primary
        self.fallback = fallback
        self.last_summary: str | None = None

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        self.last_summary = None
        try:
            with search_budget(max(2.0, _openrouter_phase_seconds())):
                rows = self.primary.search(query, news=news, max_results=max_results)
            self.last_summary = self.primary.last_summary
            if rows:
                self.name = "openrouter"
                return rows
            # a valid OpenRouter call that cited nothing — give the keyless
            # index one honest chance before reporting "no results"
            fb_rows = self.fallback.search(query, news=news, max_results=max_results)
            if fb_rows:
                self.name = f"{self.fallback.name} (openrouter cited no results)"
                return fb_rows
            self.name = "openrouter"
            return rows
        except SearchError:
            rows = self.fallback.search(query, news=news, max_results=max_results)
            self.name = f"{self.fallback.name} (openrouter unavailable)"
            return rows


# ── the seam ────────────────────────────────────────────────────────────────
class FixtureProvider:
    """Recorded page from `AURA_RESEARCH_FIXTURE` — for tests and offline demos."""

    name = "fixture"

    def __init__(self, path: str) -> None:
        self.path = path

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        try:
            with open(self.path, "rb") as fh:
                page = fh.read()
        except OSError as exc:
            raise SearchError(f"fixture not readable: {exc}") from exc
        if news or self.path.endswith(".xml") or self.path.endswith(".rss"):
            return parse_bing_news_rss(page)[:max_results]
        return parse_duckduckgo_html(page)[:max_results]


def provider_from_env() -> SearchProvider:
    fixture = os.environ.get("AURA_RESEARCH_FIXTURE")
    if fixture:
        return FixtureProvider(fixture)
    news_key = os.environ.get("AURA_NEWS_RSS_URL")
    if news_key:
        return _FixedUrlProvider(news_key)
    # v11.0 — the user's direction: internet research runs through OpenRouter
    # when its key is configured ("internet research ta openrouter samlabe");
    # the keyless DDG+Bing pair stays as the fallback so nothing is ever lost.
    if os.environ.get("OPENROUTER_API_KEY"):
        return _OpenRouterThenDefault(OpenRouterProvider(), _Default())
    return _Default()


class GoogleNewsProvider:
    """Second news wire: Google News RSS (same generic RSS shape)."""

    name = "google-news-rss"

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if not news:
            raise SearchError("GoogleNewsProvider serves news only; use a web provider")
        url = "https://news.google.com/rss/search?" + urlparse.urlencode(
            {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
        return parse_bing_news_rss(_fetch_resilient(url))[:max_results]


#: v13.26.47 (audit M-03): temporal/generic tokens that NEVER qualify a row
#: on their own — "today's weather" must not be won by CalendarDate/Today-Show
#: junk that merely contains the word "today".
_GENERIC_TOKENS = frozenset({
    "today", "tomorrow", "yesterday", "tonight", "now", "latest",
    "current", "currently", "online", "free",
})


def _rows_plausible(rows, query: str) -> bool:
    """v13.26.47 relevance guard: at least half the rows must share a query
    token (≥3 chars) with title/url/snippet. Field log 2027-01-02: Bing won
    races with module junk (TLauncher for "bitcoin price") because the race
    took the FIRST rows from anybody. Junk loses now; the next provider's
    honest rows win instead. No usable tokens (e.g. Bangla-script queries)
    disables the guard rather than filtering blind.

    M-03 refinement: a row qualifies only if it matches a DISCRIMINATIVE
    token (any non-generic content token) or ≥2 distinct query tokens —
    sharing just "today"/"free"/"online" no longer counts."""
    tokens = {t for t in re.findall(r"[a-z0-9]+", (query or "").casefold()) if len(t) >= 3}
    if not tokens or not rows:
        return True
    content = tokens - _GENERIC_TOKENS
    hits = 0
    for r in rows:
        hay = f"{r.title} {r.url} {r.snippet}".casefold()
        matched = {t for t in tokens if t in hay}
        if not content:
            if matched:            # generic-only query: old any-token rule
                hits += 1
        elif (matched & content) or len(matched) >= 2:
            hits += 1
    return hits >= max(1, (len(rows) + 1) // 2)


def _race_search(sources, *, max_results: int, wait_s: float, query: str = ""):
    """v13.26.5 — run independent providers in parallel; the first one with
    real rows wins. Sequential try-everything was the field complaint
    ("search takes forever"): one slow/blocked index no longer triples the
    wait. Returns (rows, winner_name_or_None, errors). Threads are not
    awaited past the win — socket timeouts bound them in the background.
    v13.26.47: a first finish whose rows are unrelated to the query no
    longer wins — it is discarded (named in errors) and the race continues."""
    import concurrent.futures as _cf

    errors: list[str] = []
    pool = _cf.ThreadPoolExecutor(max_workers=max(1, len(sources)),
                                  thread_name_prefix="aura-search")
    futs = {pool.submit(fn): name for name, fn in sources}
    try:
        for fut in _cf.as_completed(futs, timeout=max(1.0, wait_s)):
            name = futs[fut]
            try:
                rows = fut.result() or []
            except SearchError as exc:
                errors.append(f"{name}: {exc}")
                continue
            except Exception as exc:  # noqa: BLE001 — named, never swallowed
                errors.append(f"{name}: {exc}")
                continue
            if rows and not _rows_plausible(rows, query):
                errors.append(f"{name}: returned unrelated rows (discarded)")
                continue
            if rows:
                pool.shutdown(wait=False, cancel_futures=True)
                return list(rows)[:max_results], name, errors
        pool.shutdown(wait=False, cancel_futures=True)
        return [], None, errors
    except TimeoutError:
        pool.shutdown(wait=False, cancel_futures=True)
        raise SearchError("search timed out before any provider answered")


class _Default:
    """Keyless defaults, raced (v13.26.5; widened v13.28): web =
    DuckDuckGo vs Bing vs Mojeek vs Wikipedia, news = Bing RSS vs Google
    News RSS. First real rows win; the instance ``name`` always says who
    actually answered."""

    name = "keyless-race-rss"
    _web_ddg = DuckDuckGoProvider()
    _web_bing = BingWebProvider()
    _web_mojeek = MojeekProvider()
    _web_wiki = WikipediaProvider()
    _news_bing = BingNewsProvider()
    _news_google = GoogleNewsProvider()

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        if news:
            sources = [
                ("bing-news-rss", lambda: self._news_bing.search(
                    query, news=True, max_results=max_results)),
                ("google-news-rss", lambda: self._news_google.search(
                    query, news=True, max_results=max_results)),
            ]
        else:
            sources = [
                ("duckduckgo", lambda: self._web_ddg.search(
                    query, news=False, max_results=max_results)),
                ("bing", lambda: self._web_bing.search(
                    query, news=False, max_results=max_results)),
                ("mojeek", lambda: self._web_mojeek.search(
                    query, news=False, max_results=max_results)),
                ("wikipedia", lambda: self._web_wiki.search(
                    query, news=False, max_results=max_results)),
            ]
        rows, winner, errors = _race_search(
            sources, max_results=max_results, wait_s=_remaining(22.0), query=query)
        if rows:
            self.name = winner or "keyless (race)"
            return rows
        if errors:
            # v13.26.7: one source erroring while the others silently parsed
            # zero rows is NOT a trustworthy "no results" — zero rows from a
            # bot-walled page looks exactly the same, and that silent []
            # is what sent the planner into retry loops (13 searches in 3
            # minutes, 2025-12-25 field log). Fail honestly and name every
            # source; only an error-free all-empty race may return [].
            self.name = "keyless (race)"
            detail = "; ".join(errors)
            if len(errors) < len(sources):
                detail += "; the remaining source(s) returned no rows"
            raise SearchError("all search providers failed: " + detail)
        self.name = "keyless (race)"
        return []  # every provider answered honestly with no rows


class _FixedUrlProvider:
    """Escape hatch: a user-configured RSS endpoint (AURA_NEWS_RSS_URL)."""

    name = "custom-rss"

    def __init__(self, url: str) -> None:
        self.url = url

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        sep = "&" if "?" in self.url else "?"
        return parse_bing_news_rss(_fetch_resilient(self.url + sep + urlparse.urlencode({"q": query})))[:max_results]
