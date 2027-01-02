"""v13.26.28 — the field web-search failure (2026-12-29, user report).

The user asked about a just-released Shah Rukh Khan film ("King", out
24 December) and the agent answered that it had no tools / no knowledge
and found nothing online — while a plain Google search finds plenty.
Audit found three compounding weaknesses, none of them a hard crash:

1. Only two web indexes were raced (DuckDuckGo + Bing HTML); when both
   bot-walled the home IP (a recurring field problem since v13.26.5),
   the search honestly-but-uselessly came back empty.
2. A Bangla-script query gets near-empty results from DDG/Bing while
   Google transliterates — and spoken Banglish usually carries the
   English names, so a Latin-token retry recovers the facts.
3. The voice system prompt never told the live model to search FIRST
   for world questions — it answered from (absent) memory instead.

Fixes pinned here: a third independent index (Mojeek) and a structured
Wikipedia floor join the race; the researcher retries once with the
Latin-token variant inside the same budget (and says so via
``searched_as``); the voice prompt states the search-first rule.
"""
from __future__ import annotations

import json

import pytest

from myagent.errors import ToolFailed
from myagent.research import providers as P
from myagent.research.search import WebResearcher, _latin_variant

# ── 1. Mojeek parser ─────────────────────────────────────────────────────────

_MOJEK_HTML = b"""<html><body>
<ul class="results">
<li><a href="https://example.com/king-movie">King movie Shah Rukh Khan release date</a>
<p>King, starring Shah Rukh Khan, releases on 24 December 2026 worldwide.</p></li>
<li><a href="https://cdn.example.org/x">Another result about the film</a>
<p>Advance booking opens a week before the theatrical release.</p></li>
<li><a href="https://www.mojeek.com/search?q=king">Mojeek internal link</a>
<p>Internal pages must never become search rows.</p></li>
</ul></body></html>"""


def test_mojeek_parser_extracts_rows_and_skips_internal_links():
    rows = P.parse_mojeek_html(_MOJEK_HTML)
    assert [r.title for r in rows] == [
        "King movie Shah Rukh Khan release date",
        "Another result about the film",
    ]
    assert rows[0].url == "https://example.com/king-movie"
    assert "24 December 2026" in rows[0].snippet


def test_mojeek_parser_junk_html_yields_no_rows_not_garbage():
    assert P.parse_mojeek_html(b"<html><body>nothing here</body></html>") == []
    assert P.parse_mojeek_html(b"") == []


def test_mojeek_provider_blocked_page_raises_honestly(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url: b"Please enable JavaScript captcha")
    with pytest.raises(P.SearchError, match="bot-challenge|no results|no parseable"):
        P.MojeekProvider().search("king movie", news=False, max_results=5)


def test_mojeek_provider_no_results_page_is_honest_empty(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url: b"<html>No results found for your query</html>")
    assert P.MojeekProvider().search("zzzqqqunknown", news=False, max_results=5) == []


def test_mojeek_provider_refuses_news(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url: _MOJEK_HTML)
    with pytest.raises(P.SearchError, match="does not serve news"):
        P.MojeekProvider().search("king movie", news=True, max_results=5)


# ── 2. Wikipedia OpenSearch floor ────────────────────────────────────────────

def _wiki_payload():
    return json.dumps([
        "King Shah Rukh Khan",
        ["King (2026 film)", "Shah Rukh Khan"],
        ["Upcoming action film directed by Siddharth Anand.",
         "Indian actor and producer."],
        ["https://en.wikipedia.org/wiki/King_(2026_film)",
         "https://en.wikipedia.org/wiki/Shah_Rukh_Khan"],
    ]).encode("utf-8")


def test_wikipedia_parser_shapes_rows():
    rows = P.parse_wikipedia_opensearch(_wiki_payload())
    assert len(rows) == 2
    assert rows[0].title == "King (2026 film)"
    assert rows[0].url.startswith("https://en.wikipedia.org/")
    assert "Siddharth Anand" in rows[0].snippet


def test_wikipedia_parser_rejects_bad_shapes():
    with pytest.raises(P.SearchError):
        P.parse_wikipedia_opensearch(b"not json")
    with pytest.raises(P.SearchError):
        P.parse_wikipedia_opensearch(b'["q", [], []]')   # only 3 slots


def test_wikipedia_provider_prefers_bengali_host_for_bangla_script(monkeypatch):
    seen: list[str] = []

    def fake_fetch(url):
        seen.append(url)
        return _wiki_payload()

    monkeypatch.setattr(P, "_fetch_resilient", fake_fetch)
    rows = P.WikipediaProvider().search("কিং মুভি শাহরুখ খান", news=False, max_results=5)
    assert rows
    assert seen and "bn.wikipedia.org" in seen[0]


def test_wikipedia_provider_refuses_news(monkeypatch):
    monkeypatch.setattr(P, "_fetch_resilient", lambda url: _wiki_payload())
    with pytest.raises(P.SearchError, match="does not serve news"):
        P.WikipediaProvider().search("king", news=True, max_results=5)


def test_has_bengali_script_detection():
    assert P._has_bengali_script("কিং মুভি")
    assert not P._has_bengali_script("King movie")


# ── 3. the race: a third index can carry the search ──────────────────────────

class _Err:
    def search(self, query, *, news, max_results):
        raise P.SearchError("bot wall")


class _Empty:
    def search(self, query, *, news, max_results):
        return []


class _Rows:
    def __init__(self, title):
        self.title = title

    def search(self, query, *, news, max_results):
        # v13.26.47: race relevance guard — a real provider's rows answer the
        # query; the snippet carries it so the fixture stays plausible.
        return [P.SearchResult(url="https://example.com/r", title=self.title,
                               snippet=f"result for {query}")]


def test_default_mojeek_wins_when_ddg_and_bing_fail():
    prov = P._Default()
    prov._web_ddg = _Err()
    prov._web_bing = _Err()
    prov._web_mojeek = _Rows("Mojeek winner")
    prov._web_wiki = _Empty()
    rows = prov.search("king movie shah rukh khan", news=False, max_results=5)
    assert rows and rows[0].title == "Mojeek winner"
    assert prov.name == "mojeek"


def test_default_wikipedia_wins_when_html_indexes_fail():
    prov = P._Default()
    prov._web_ddg = _Err()
    prov._web_bing = _Empty()
    prov._web_mojeek = _Err()
    prov._web_wiki = _Rows("Wiki winner")
    rows = prov.search("king movie", news=False, max_results=5)
    assert rows and rows[0].title == "Wiki winner"
    assert prov.name == "wikipedia"


# ── 4. the Latin-token retry ladder ──────────────────────────────────────────

def test_latin_variant_extraction():
    assert _latin_variant("কিং মুভি King movie Shah Rukh Khan") == "King movie Shah Rukh Khan"
    assert _latin_variant("King movie") is None          # already pure Latin
    assert _latin_variant("কিং মুভি শাহরুখ খান") is None  # pure Bangla script: one attempt


class _ScriptSensitive:
    """Mimics DDG/Bing field behaviour: Bangla script → nothing, Latin → rows."""
    name = "script-sensitive"

    def search(self, query, *, news, max_results):
        if P._has_bengali_script(query):
            return []
        return [P.SearchResult(url="https://example.com/king",
                               title="King (2026 film)", snippet="24 December 2026")]


def test_researcher_retries_with_latin_variant_and_says_so():
    out = WebResearcher(provider=_ScriptSensitive()).search_web(
        "কিং মুভি King movie শাহরুখ খান", max_results=5)
    assert out["results"] and out["results"][0]["title"] == "King (2026 film)"
    assert out["searched_as"] == "King movie"
    assert out["query"] != out["searched_as"]


class _AlwaysBotWall:
    name = "always-walled"

    def search(self, query, *, news, max_results):
        raise P.SearchError("bot-challenge page (no results)")


def test_researcher_all_attempts_blocked_fails_naming_both():
    with pytest.raises(ToolFailed, match="live search unavailable") as ei:
        WebResearcher(provider=_AlwaysBotWall()).search_web("কিং King movie")
    msg = str(ei.value)
    assert "King movie" in msg          # the Latin attempt is named too


def test_researcher_pure_latin_query_makes_one_attempt():
    calls: list[str] = []

    class Counting:
        name = "counting"

        def search(self, query, *, news, max_results):
            calls.append(query)
            return [P.SearchResult(url="https://example.com/a", title="A", snippet="s")]

    out = WebResearcher(provider=Counting()).search_web("King movie release date")
    assert calls == ["King movie release date"]
    assert "searched_as" not in out     # first attempt worked: nothing to confess


# ── 5. the voice prompt carries the search-first rule ────────────────────────

def test_voice_prompt_tells_model_to_search_first():
    src = open("apps/desktop/src-tauri/src/voice.rs", encoding="utf-8").read()
    assert "call search_web FIRST" in src
    assert 'never say \\"I don\'t know\\"' in src
