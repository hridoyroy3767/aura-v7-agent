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

import html as html_mod
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib import parse as urlparse
from urllib import request as urlrequest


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
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) aura-v7-research/1.0"


def _fetch(url: str) -> bytes:
    req = urlrequest.Request(url, headers={"User-Agent": _UA})
    try:
        with urlrequest.urlopen(req, timeout=_TIMEOUT) as resp:   # noqa: S310 — https endpoints we build
            if getattr(resp, "status", 200) >= 400:
                raise SearchError(f"search endpoint returned HTTP {resp.status}")
            return resp.read()
    except SearchError:
        raise
    except Exception as exc:  # noqa: BLE001 — any transport failure, honestly named
        raise SearchError(f"search request failed: {exc}") from exc


def _fetch_resilient(url: str, *, attempts: int = 2) -> bytes:
    """One network blip must not dead-end a tool call — retry before giving up."""
    last: SearchError | None = None
    for attempt in range(max(1, attempts)):
        try:
            return _fetch(url)
        except SearchError as exc:
            last = exc
            if attempt + 1 < attempts:
                time.sleep(0.4)
    raise last if last else SearchError("search request failed")


def _clean_url(raw: str, base: str = "https://duckduckgo.com/") -> str | None:
    """Accept http(s) only; unwrap DDG redirect wrappers; drop everything else."""
    raw = html_mod.unescape(raw.strip())
    if raw.startswith("//"):
        raw = "https:" + raw
    if "duckduckgo.com/l/" in raw:
        qs = urlparse.urlparse(raw).query
        target = urlparse.parse_qs(qs).get("uddg", [""])[0]
        raw = target
    if not raw:
        return None
    parts = urlparse.urlparse(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return raw


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    return " ".join(html_mod.unescape(text).split())


# ── DuckDuckGo HTML endpoint (web) ────────────────────────────────────────────
_RESULT_A = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                       re.S)
_RESULT_SNIPPET = re.compile(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', re.S)
_ANY_SNIPPET = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)


def parse_duckduckgo_html(page: bytes) -> list[SearchResult]:
    text = page.decode("utf-8", errors="replace")
    titles = [(u, _strip_tags(t)) for u, t in _RESULT_A.findall(text)]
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
            results = parse(page)
            if results:
                return results[:max_results]
        if fetched_any:  # the index answered; it genuinely had nothing parsable
            return []
        raise SearchError("all search endpoints failed: " + "; ".join(errors))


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
    return _Default()


class _Default:
    """Web from DDG, news from Bing RSS — the keyless default pair."""

    name = "ddg+bing-rss"
    _web = DuckDuckGoProvider()
    _news = BingNewsProvider()

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        return (self._news if news else self._web).search(
            query, news=news, max_results=max_results)


class _FixedUrlProvider:
    """Escape hatch: a user-configured RSS endpoint (AURA_NEWS_RSS_URL)."""

    name = "custom-rss"

    def __init__(self, url: str) -> None:
        self.url = url

    def search(self, query: str, *, news: bool, max_results: int) -> list[SearchResult]:
        sep = "&" if "?" in self.url else "?"
        return parse_bing_news_rss(_fetch_resilient(self.url + sep + urlparse.urlencode({"q": query})))[:max_results]
