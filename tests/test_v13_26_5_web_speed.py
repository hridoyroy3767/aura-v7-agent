"""v13.26.5 — web search that answers fast and honestly on ANY topic.

Field complaint: the agent "cannot do websites" and internet answers were
slow/wrong. Root causes found in audit: DDG alone (one operator, frequent
bot-challenge pages parsed as silent empty results), everything tried
sequentially (worst case ~a minute), OpenRouter's ladder able to eat the
whole shared budget before the keyless fallback, a toy User-Agent on
read_page, and no planner guidance to search at all for current facts.

Pins: Bing web parsing, challenge-page detection = failure (not empty),
the parallel race (first real rows win), the OpenRouter phase cap leaving
the fallback its reserve, Google News as second news wire, gzip+UA on
read_page, and the search guidance in the planner prompt.
"""
import gzip
import time
import urllib.request

import pytest

from myagent.providers.router import build_messages
from myagent.research import providers as P
from myagent.tools.browser import HttpFetchBackend

BING_PAGE = b"""<html><body><ol id="b_results">
<li class="b_algo"><h2><a href="https://example.com/a">Example A</a></h2><p>Snippet one</p></li>
<li class="b_algo"><h2><a href="/ck/a?u=abc123">Wrapped result</a></h2><p>Snippet two</p></li>
</ol></body></html>"""

RSS_PAGE = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>News one</title><link>https://news.example.com/1</link>
<description>Body one</description><pubDate>Sat, 27 Dec 2026 08:00:00 GMT</pubDate></item>
</channel></rss>"""

CHALLENGE = (b"<html><body>Unfortunately, bots use DuckDuckGo too. "
             b"Please complete the captcha. anomaly-modal</body></html>")


def test_parse_bing_html_extracts_rows():
    rows = P.parse_bing_html(BING_PAGE)
    assert [r.title for r in rows] == ["Example A", "Wrapped result"]
    assert rows[0].url == "https://example.com/a"
    assert rows[0].snippet == "Snippet one"
    assert rows[1].url.startswith("https://www.bing.com/ck/a")


def test_blocked_markers_detect_challenge_pages():
    assert P._looks_blocked(CHALLENGE)
    assert not P._looks_blocked(BING_PAGE)


def test_ddg_challenge_page_is_an_honest_failure_not_empty(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url, **k: CHALLENGE)
    with pytest.raises(P.SearchError) as exc:
        P.DuckDuckGoProvider().search("anything", news=False, max_results=5)
    assert "blocking" in str(exc.value)


def test_race_first_real_rows_win_fast():
    def slow_good():
        time.sleep(0.8)
        return [P.SearchResult("https://slow.example/", "Slow", "")]

    def fast_good():
        time.sleep(0.02)
        return [P.SearchResult("https://fast.example/", "Fast", "")]

    t0 = time.monotonic()
    rows, winner, _ = P._race_search(
        [("slow", slow_good), ("fast", fast_good)], max_results=5, wait_s=5.0)
    assert winner == "fast" and rows[0].title == "Fast"
    assert time.monotonic() - t0 < 0.6


def test_race_waits_for_rows_when_fast_source_is_empty():
    def fast_empty():
        return []

    def slow_good():
        time.sleep(0.25)
        return [P.SearchResult("https://slow.example/", "Slow", "")]

    rows, winner, _ = P._race_search(
        [("empty", fast_empty), ("slow", slow_good)], max_results=5, wait_s=5.0)
    assert winner == "slow" and rows[0].title == "Slow"


def test_race_collects_errors_when_all_fail():
    def boom():
        raise P.SearchError("down")

    rows, winner, errors = P._race_search(
        [("a", boom), ("b", boom)], max_results=5, wait_s=5.0)
    assert rows == [] and winner is None and len(errors) == 2


def test_default_race_names_bing_when_ddg_is_down(monkeypatch):
    def fake(url, **k):
        if "bing.com/search" in url:
            return BING_PAGE
        raise P.SearchError("search request failed: blocked")

    monkeypatch.setattr(P, "_fetch_resilient", fake)
    prov = P._Default()
    rows = prov.search("example", news=False, max_results=5)  # v13.26.47: tokens match fixture rows
    assert rows and rows[0].title == "Example A"
    assert prov.name == "bing"


def test_openrouter_phase_reserves_fallback_time(monkeypatch):
    monkeypatch.setattr(P, "_deadline", None)
    assert P._openrouter_phase_seconds() == 35.0
    monkeypatch.setattr(P, "_deadline", time.monotonic() + 60.0)
    assert P._openrouter_phase_seconds() == 35.0
    monkeypatch.setattr(P, "_deadline", time.monotonic() + 15.0)
    assert P._openrouter_phase_seconds() == 0.0  # too little left: skip primary


def test_google_news_rss_provider_parses(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url, **k: RSS_PAGE)
    rows = P.GoogleNewsProvider().search("dhaka", news=True, max_results=5)
    assert rows[0].title == "News one"
    assert rows[0].published == "2026-12-27"


def test_read_page_handles_gzip_and_sends_browser_ua(monkeypatch):
    html = "<html><head><title>T</title></head><body><p>Hello gzip world</p></body></html>"
    payload = gzip.compress(html.encode("utf-8"))
    seen = {}

    class FakeResp:
        headers = type("H", (), {"get_content_charset": staticmethod(lambda: "utf-8")})()

        def read(self, n=-1):
            return payload

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["ua"] = req.get_header("User-agent") or ""
        seen["timeout"] = timeout
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    page = HttpFetchBackend().read("https://example.com/x")
    assert "Hello gzip world" in page.text
    assert "Chrome" in seen["ua"]


def test_planner_prompt_tells_model_to_search():
    msgs = build_messages("dhaka r ajker khobor ki", tools=[])
    # v13.26.44 wording: best available search tool (builtin or MCP verb),
    # and a user-named tool/server is mandatory.
    assert "best search tool" in msgs[0].content
    assert "search_web" in msgs[0].content
    assert "you MUST use that named tool" in msgs[0].content
