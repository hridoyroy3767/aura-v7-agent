"""v13.26.7 — the field search failure (2026-12-27 session, user report).

The session log showed `search_web ok` twice and then a 15 s
`system_doctor`, while the user saw search simply not work. Root causes
found in code:

1. Every runtime fetch wore the bot-named UA
   "… aura-v7-research/1.0" — DuckDuckGo/Bing answered with bot
   challenges, so live search parsed to zero rows on the user's PC
   (the v13.26.5 Chrome-UA fix only reached read_page, not search).
2. A bot-walled page that parsed to zero rows was indistinguishable
   from "the index has nothing", so `_Default` returned a silent []
   success and the planner looped (13 searches in 3 minutes in the
   2025-12-25 field log) or detoured into diagnostics.
3. Nothing logged provider/rows/reason — a week of failures left only
   "tool search_web ok ms=…" in the logs.

These tests pin the fix: real browser UA on the wire, Bing's current
challenge wording detected, a wall page raised as a failure (never a
silent empty), parsers that survive attribute reordering and Bing
re-skins, and per-search diagnostics in the log.
"""
import gzip
import logging

import pytest

from myagent import net
from myagent.errors import ToolFailed
from myagent.research import providers as P
from myagent.research.search import WebResearcher

BROWSER_UA_MARK = "Chrome/131.0.0.0"


class _Resp:
    def __init__(self, body: bytes, headers=None):
        self._body = body
        self.headers = headers or {}
        self.status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self._body


# ── 1. the wire must look like a browser, not a bot ─────────────────────────

def test_https_open_sends_browser_ua_and_language(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None, context=None):
        seen["req"] = req
        return _Resp(b"<html>ok</html>")

    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    body = net.https_open("https://html.duckduckgo.com/html/?q=test", timeout=5.0)
    assert body == b"<html>ok</html>"
    ua = seen["req"].get_header("User-agent") or ""
    assert BROWSER_UA_MARK in ua
    assert "aura-v7-research" not in ua
    assert "bn" in (seen["req"].get_header("Accept-language") or "")


def test_https_open_decompresses_gzip(monkeypatch):
    payload = gzip.compress(b"hello search world")

    def fake_urlopen(req, timeout=None, context=None):
        return _Resp(payload, headers={"Content-Encoding": "gzip"})

    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    assert net.https_open("https://www.bing.com/search?q=x", timeout=5.0) == b"hello search world"


def test_no_bot_ua_remains_in_runtime_sources():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent / "runtime" / "myagent"
    offenders = []
    for path in root.rglob("*.py"):
        if "aura-v7-research" in path.read_text(encoding="utf-8", errors="replace"):
            offenders.append(str(path.relative_to(root)))
    assert offenders == []


# ── 2. challenge pages are failures, never silent empties ───────────────────

def test_bing_current_challenge_wording_is_blocked():
    page = (b"<html><body>One last step<br>Please solve the challenge below "
            b"to continue.<div class='h-captcha'></div></body></html>")
    assert P._looks_blocked(page) is True
    assert P._looks_blocked(b"<html><li class='b_algo'>real results</li></html>") is False


def test_bing_wall_page_without_markers_still_raises(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient",
                        lambda url, **k: b"<html><body>Continue</body></html>")
    with pytest.raises(P.SearchError, match="no parseable results"):
        P.BingWebProvider().search("anything", news=False, max_results=5)


def test_bing_genuine_no_results_page_returns_empty(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient",
                        lambda url, **k: b"<html><body>There are no results "
                                         b"for this query.</body></html>")
    assert P.BingWebProvider().search("zzzqqq", news=False, max_results=5) == []


# ── 3. parsers survive layout drift ─────────────────────────────────────────

def test_bing_html_fallback_without_b_algo_wrapper():
    # v13.26.47: the reskin fallback lives INSIDE <ol id="b_results"> only —
    # a bare page of module <h2>s parses to NO rows (field log 2027-01-02:
    # that whole-page fallback answered "bitcoin price" with TLauncher).
    page = (b'<ol id="b_results"><div class="b_rich"><h2><a href="https://example.com/a" '
            b'h="ID=SERP,1">Title A</a></h2><p>Snippet A text here.</p></div></ol>')
    rows = P.parse_bing_html(page)
    assert len(rows) == 1
    assert rows[0].title == "Title A"
    assert rows[0].snippet == "Snippet A text here."
    assert rows[0].url == "https://example.com/a"
    bare = (b'<div class="b_rich"><h2><a href="https://example.com/a" '
            b'h="ID=SERP,1">Title A</a></h2><p>Snippet A text here.</p></div>')
    assert P.parse_bing_html(bare) == []


def test_duckduckgo_html_href_before_class_parses():
    page = (b'<a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fx'
            b'&amp;rut=1" class="result__a">Title X</a>'
            b'<a class="result__snippet" href="//duckduckgo.com/l/?uddg=x">Snip X</a>')
    rows = P.parse_duckduckgo_html(page)
    assert len(rows) == 1
    assert rows[0].title == "Title X"
    assert rows[0].url == "https://example.com/x"
    assert rows[0].snippet == "Snip X"


# ── 4. the race: partial failure is never a silent empty ────────────────────

class _Err:
    def search(self, query, *, news, max_results):
        raise P.SearchError("bot-challenge page (no results)")


class _Empty:
    def search(self, query, *, news, max_results):
        return []


class _Rows:
    def __init__(self, title):
        self.title = title

    def search(self, query, *, news, max_results):
        # v13.26.47: race relevance guard — fixture rows answer the query.
        return [P.SearchResult(url="https://example.com/r", title=self.title,
                               snippet=f"result for {query}")]


def test_default_partial_failure_raises_instead_of_silent_empty():
    prov = P._Default()
    prov._web_ddg = _Err()
    prov._web_bing = _Empty()
    prov._web_mojeek = _Empty()   # v13.28: the race has four web sources now
    prov._web_wiki = _Empty()
    with pytest.raises(P.SearchError, match="all search providers failed") as ei:
        prov.search("anything", news=False, max_results=5)
    assert "returned no rows" in str(ei.value)


def test_default_both_honestly_empty_returns_empty():
    prov = P._Default()
    prov._web_ddg = _Empty()
    prov._web_bing = _Empty()
    prov._web_mojeek = _Empty()
    prov._web_wiki = _Empty()
    assert prov.search("obscure query", news=False, max_results=5) == []


def test_default_rows_win_even_when_other_source_errors():
    prov = P._Default()
    prov._web_ddg = _Err()
    prov._web_bing = _Rows("Winner")
    prov._web_mojeek = _Err()
    prov._web_wiki = _Err()
    rows = prov.search("anything", news=False, max_results=5)
    assert rows and rows[0].title == "Winner"
    assert prov.name == "bing"


# ── 5. the researcher logs why, and says empty out loud ─────────────────────

class _FakeProv:
    name = "bing-html"

    def __init__(self, rows=None, error=None):
        self._rows = rows or []
        self._error = error

    def search(self, query, *, news, max_results):
        if self._error:
            raise P.SearchError(self._error)
        return self._rows


def test_researcher_empty_live_result_carries_note_and_logs(caplog):
    caplog.set_level(logging.INFO, logger="aura.search")
    out = WebResearcher(provider=_FakeProv()).search_web("some query")
    assert out["results"] == []
    assert "no results" in out["note"]
    assert "rows=0" in caplog.text and "provider=bing-html" in caplog.text


def test_researcher_failure_logs_reason_and_raises_toolfailed(caplog):
    caplog.set_level(logging.WARNING, logger="aura.search")
    with pytest.raises(ToolFailed, match="live search unavailable"):
        WebResearcher(provider=_FakeProv(error="bing bot wall")).search_web("q")
    assert "search failed" in caplog.text
    assert "bing bot wall" in caplog.text
