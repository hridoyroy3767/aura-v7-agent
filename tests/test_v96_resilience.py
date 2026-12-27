"""v9.6 field-bug pins: the keyless research providers must survive one flaky
network event and a blocked/changed primary endpoint.

The installed app answered "technical error" to every news/search request —
the provider chain had a single endpoint, a single attempt, and a 12 s window.
"""
from __future__ import annotations

from myagent.research import providers as P

LITE_PAGE = b"""<html><table>
<tr><td><a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fex.com%2Fa&amp;rut=x" class="result-link">First result</a></td>
<td class="result-snippet">Snippet one</td></tr>
<tr><td><a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fex.com%2Fb&amp;rut=y" class="result-link">Second result</a></td>
<td class="result-snippet">Snippet two</td></tr>
</table></html>"""

HTML_PAGE = b"""<html><div class="results">
<a class="result__a" href="https://ex.com/main">Main result</a>
<a class="result__snippet" href="https://ex.com/main">Main snippet</a>
</div></html>"""


def test_parse_duckduckgo_lite_extracts_rows():
    rows = P.parse_duckduckgo_lite(LITE_PAGE)
    assert [r.title for r in rows] == ["First result", "Second result"]
    assert rows[0].url == "https://ex.com/a"
    assert rows[0].snippet == "Snippet one"


def test_html_endpoint_is_preferred_when_it_answers(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url, **k: HTML_PAGE if "html." in url else LITE_PAGE)
    rows = P.DuckDuckGoProvider().search("aura", news=False, max_results=5)
    assert rows[0].title == "Main result"


def test_provider_falls_back_to_the_lite_endpoint_when_html_fails(monkeypatch):
    def fake(url, **k):
        if "html.duckduckgo.com" in url:
            raise P.SearchError("search request failed: boom")
        return LITE_PAGE
    monkeypatch.setattr(P, "_fetch_resilient", fake)
    rows = P.DuckDuckGoProvider().search("aura", news=False, max_results=5)
    assert rows and rows[0].title == "First result"


def test_provider_returns_empty_honestly_when_the_index_has_no_rows(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url, **k: b"<html>no rows</html>")
    assert P.DuckDuckGoProvider().search("aura", news=False, max_results=5) == []


def test_provider_raises_with_both_endpoints_down(monkeypatch):
    def fake(url, **k):
        raise P.SearchError("search request failed: down")
    monkeypatch.setattr(P, "_fetch_resilient", fake)
    try:
        P.DuckDuckGoProvider().search("aura", news=False, max_results=5)
    except P.SearchError as exc:
        assert "all search endpoints failed" in str(exc)
    else:  # pragma: no cover — the failure contract
        raise AssertionError("SearchError expected when every endpoint is down")


def test_fetch_resilient_retries_once_before_failing(monkeypatch):
    attempts: list[int] = []

    def flaky(url):
        attempts.append(1)
        if len(attempts) == 1:
            raise P.SearchError("blip")
        return b"ok"

    monkeypatch.setattr(P, "_fetch", flaky)
    monkeypatch.setattr(P.time, "sleep", lambda _s: None)
    assert P._fetch_resilient("https://x") == b"ok"
    assert len(attempts) == 2


def test_bing_news_uses_the_resilient_fetch(monkeypatch):
    calls: list[str] = []
    rss = (b'<?xml version="1.0"?><rss><channel><item><title>Old quake</title>'
           b'<link>https://ex.com/n</link><description>d</description>'
           b'<pubDate>Mon, 02 Feb 2026 03:04:05 GMT</pubDate></item></channel></rss>')
    monkeypatch.setattr(P, "_fetch_resilient", lambda url, **k: (calls.append(url), rss)[1])
    rows = P.BingNewsProvider().search("today", news=True, max_results=5)
    assert calls and "bing.com/news" in calls[0]
    assert rows[0].title == "Old quake"
