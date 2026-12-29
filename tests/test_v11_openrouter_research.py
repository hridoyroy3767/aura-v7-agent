"""v11.0 — internet research runs through OpenRouter, with honest fallbacks.

Field request (2026-12-24): "Tavily recharch er jaygay openrouter er API boasate
cai mane internet recharch ta openrouter samlabe" — the user wants AURA's internet
research handled by their OpenRouter key instead of Tavily.

Pinned here:
1. provider_from_env picks OpenRouter ONLY when OPENROUTER_API_KEY is set —
   otherwise the keyless DDG+Bing default is untouched (zero capability loss).
2. OpenRouterProvider turns the standardized url_citation annotations into
   contract-shaped rows (url/title/snippet) — nothing invented; inline markdown
   citations are the fallback when annotations are missing.
3. The request chain is: openrouter:web_search server tool → web plugin → the
   "openrouter/auto" model when the configured model refuses both shapes.
4. A failed OpenRouter call falls back to DDG/Bing with an honest provider name
   ("... (openrouter unavailable)") instead of failing the tool.
5. The model's own answer rides along as the bounded "summary" field; the
   verifier's pinned keys are all still present.
"""
from __future__ import annotations

import json
import urllib.error

import pytest

from myagent import net
from myagent.research import providers as prov_mod
from myagent.research.providers import (OpenRouterProvider, SearchError,
                                        provider_from_env)
from myagent.research.search import WebResearcher


def _clear_env(monkeypatch):
    for var in ("AURA_RESEARCH_FIXTURE", "AURA_NEWS_RSS_URL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(var, raising=False)


class _Resp:
    def __init__(self, message):
        self._message = message
        self.status = 200

    def read(self, n=None):
        return json.dumps({"choices": [{"message": self._message}]}).encode()


def _fake_post(message, seen, *, fail_codes=None):
    def fake_post(url, headers, payload, timeout):
        seen.append({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        if fail_codes and len(seen) in fail_codes:
            code = fail_codes[len(seen)]
            raise urllib.error.HTTPError(url, code, f"HTTP {code}", None, None)
        return {"choices": [{"message": message}]}
    return fake_post


CITED = {
    "role": "assistant",
    "content": "খুলনার আবহাওয়া আজ রৌদ্রোজ্জ্বল। [example.com](https://example.com/weather)",
    "annotations": [
        {"type": "url_citation", "url_citation": {
            "url": "https://example.com/weather", "title": "Khulna Weather",
            "content": "Sunny, 31°C."}},
        {"type": "url_citation", "url_citation": {
            "url": "https://bdnews.example.com/1", "title": "BD News", "content": "Latest."}},
        {"type": "other", "foo": "bar"},   # ignored — only url_citation counts
    ],
}

ANNOTATIONLESS = {
    "role": "assistant",
    "content": "দেখো [প্রথম সূত্র](https://a.example.com/1) এবং [দ্বিতীয়](https://b.example.com/2)।",
}


# ── 1. the seam: OpenRouter only when its key exists ──────────────────────────
def test_without_openrouter_key_the_keyless_default_is_untouched(monkeypatch):
    _clear_env(monkeypatch)
    p = provider_from_env()
    assert p.name == "keyless-race-rss"        # exactly the v9.x behaviour


def test_with_openrouter_key_the_chain_prefers_openrouter(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    p = provider_from_env()
    assert p.name == "openrouter"
    assert isinstance(p.primary, OpenRouterProvider)
    assert p.fallback.name == "keyless-race-rss"


def test_fixture_still_wins_for_offline_tests(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    page = tmp_path / "p.html"
    page.write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("AURA_RESEARCH_FIXTURE", str(page))
    assert provider_from_env().name == "fixture"


# ── 2. rows from real citations, nothing invented ─────────────────────────────
def test_annotations_become_contract_rows(monkeypatch):
    seen = []
    monkeypatch.setattr(net, "https_post_json", _fake_post(CITED, seen))
    p = OpenRouterProvider(api_key="sk-or-test", endpoint="https://openrouter.ai/api/v1",
                           model="openrouter/auto")
    rows = p.search("খুলনার আবহাওয়া", news=False, max_results=8)
    assert len(rows) == 2                      # the non-citation annotation is dropped
    assert rows[0].url == "https://example.com/weather"
    assert rows[0].title == "Khulna Weather"
    assert rows[0].snippet == "Sunny, 31°C."
    assert rows[0].published is None           # honest — no date was given
    assert p.last_summary and "খুলনা" in p.last_summary
    # the current server-tool shape was tried first, with the user's Bearer key
    assert seen[0]["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0]["headers"]["authorization"] == "Bearer sk-or-test"
    assert seen[0]["payload"]["tools"][0]["type"] == "openrouter:web_search"


def test_inline_markdown_citations_are_the_fallback_when_no_annotations(monkeypatch):
    seen = []
    monkeypatch.setattr(net, "https_post_json", _fake_post(ANNOTATIONLESS, seen))
    p = OpenRouterProvider(api_key="sk-or-test", model="openrouter/auto")
    rows = p.search("q", news=False, max_results=8)
    assert [r.url for r in rows] == ["https://a.example.com/1", "https://b.example.com/2"]
    assert rows[0].title == "প্রথম সূত্র"


def test_news_mode_asks_for_news(monkeypatch):
    seen = []
    monkeypatch.setattr(net, "https_post_json", _fake_post(CITED, seen))
    p = OpenRouterProvider(api_key="sk-or-test", model="openrouter/auto")
    p.search("বাংলাদেশ", news=True, max_results=3)
    assert "recent news" in seen[0]["payload"]["messages"][0]["content"]


# ── 3. the request-shape chain ────────────────────────────────────────────────
def test_tool_refused_falls_back_to_the_web_plugin(monkeypatch):
    seen = []
    monkeypatch.setattr(net, "https_post_json", _fake_post(CITED, seen, fail_codes={1: 400}))
    p = OpenRouterProvider(api_key="sk-or-test", model="some/model")
    rows = p.search("q", news=False, max_results=2)
    assert len(seen) == 2
    assert "tools" in seen[0]["payload"] and "plugins" in seen[1]["payload"]
    assert seen[1]["payload"]["plugins"][0]["id"] == "web"
    assert rows and rows[0].url.startswith("https://")


def test_configured_model_refused_everywhere_tries_openrouter_auto(monkeypatch):
    seen = []
    # 1st: tool+configured → 400, 2nd: plugin+configured → 422, 3rd: tool+auto → OK
    monkeypatch.setattr(net, "https_post_json", _fake_post(CITED, seen, fail_codes={1: 400, 2: 422}))
    p = OpenRouterProvider(api_key="sk-or-test", model="free/no-tools")
    rows = p.search("q", news=False, max_results=2)
    assert [s["payload"]["model"] for s in seen] == ["free/no-tools", "free/no-tools", "openrouter/auto"]
    assert rows


def test_bad_key_is_an_honest_search_error(monkeypatch):
    def fake_post(url, headers, payload, timeout):
        raise urllib.error.HTTPError(url, 401, "HTTP 401", None, None)
    monkeypatch.setattr(net, "https_post_json", fake_post)
    p = OpenRouterProvider(api_key="bad", model="openrouter/auto")
    with pytest.raises(SearchError) as exc:
        p.search("q", news=False, max_results=2)
    assert "rejected the API key" in str(exc.value)


def test_missing_key_is_named_not_swallowed(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    p = OpenRouterProvider(api_key="")
    with pytest.raises(SearchError) as exc:
        p.search("q", news=False, max_results=2)
    assert "key is not set" in str(exc.value)


# ── 4. zero capability loss: the keyless fallback ─────────────────────────────
def test_openrouter_failure_falls_back_to_ddg_with_honest_name(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")

    def dead(url, headers, payload, timeout):
        raise OSError("network down")
    monkeypatch.setattr(net, "https_post_json", dead)

    from myagent.research.providers import SearchResult

    class FakeDDG:
        name = "keyless-race-rss"
        def search(self, query, *, news, max_results):
            return [SearchResult(url="https://ddg.example.com/x", title="DDG hit", snippet="s", published=None)]
    monkeypatch.setattr(prov_mod, "_Default", FakeDDG)   # seam swaps cleanly
    p = provider_from_env()
    rows = p.search("q", news=False, max_results=3)
    assert rows[0].url == "https://ddg.example.com/x"
    assert "openrouter unavailable" in p.name          # who answered is said out loud


def test_empty_citations_gives_ddg_a_chance(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    seen = []
    # OpenRouter answers but cites nothing
    monkeypatch.setattr(net, "https_post_json", _fake_post({"role": "assistant", "content": "উত্তর আছে, সূত্র নেই"}, seen))

    from myagent.research.providers import SearchResult

    class FakeDDG:
        name = "keyless-race-rss"
        def search(self, query, *, news, max_results):
            return [SearchResult(url="https://ddg.example.com/y", title="DDG hit", snippet="s", published=None)]
    monkeypatch.setattr(prov_mod, "_Default", FakeDDG)
    p = provider_from_env()
    rows = p.search("q", news=False, max_results=3)
    assert rows[0].url == "https://ddg.example.com/y"
    assert "cited no results" in p.name


# ── 5. the researcher carries the summary through, contract intact ────────────
def test_researcher_adds_summary_and_keeps_pinned_keys(monkeypatch):
    monkeypatch.delenv("AURA_RESEARCH_FIXTURE", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    seen = []
    monkeypatch.setattr(net, "https_post_json", _fake_post(CITED, seen))
    researcher = WebResearcher(provider=OpenRouterProvider(api_key="sk-or-test", model="openrouter/auto"))
    out = researcher.search_web("খুলনার আবহাওয়া", max_results=8)
    # verifier-pinned keys, all present
    for key in ("query", "provider", "checked_at", "live", "results"):
        assert key in out
    assert isinstance(out["results"], list) and len(out["results"]) == 2
    assert out["summary"].startswith("খুলনার আবহাওয়া আজ")
    assert out["provider"] == "openrouter" and out["live"] is True
