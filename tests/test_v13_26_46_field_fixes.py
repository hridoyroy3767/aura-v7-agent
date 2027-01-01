"""v13.26.46 — field-log fixes (sessions 2026-12-31_075630 + 2027-01-01_213431).

1. Bing HTML parser: exact-class regex stopped matching (Bing added
   classes) → loose fallback harvested page-module <h2>s ("Bitcoin price"
   answered with Google Help / ChatGPT titles). Now start-sliced per
   b_algo block + b_results-scoped fallback; ck/apiclick redirectors unwrap.
2. MCP auto-search never engaged: DDG tool names (duckduckgo_web_search,
   search) matched no read-prefix → CONFIRM → filtered out. classify now
   treats search-shaped tools on web_search servers (and by name shape) as
   reads; executor logs WHY when routing declines.
3. Provider diagnostics: sanitizer collapsed classified reasons to bare
   "unavailable"; Gemini transport sites dropped the cause. Reasons now
   survive (URL/secret-bearing text still collapses).
4. Memory extraction backoff (was: full provider chain + WARNING on every
   line during an outage — 35 warnings in one HP session).
5. Relative file paths anchored under ~/Documents instead of dying
   E_SCOPE_DENIED against the sidecar cwd; OneDrive-synced user folders
   added to allow-roots; scope denial names the allowed folders.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── Bing parser ────────────────────────────────────────────────────────────

def _ck(target: str) -> str:
    token = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?p=abc&u=a1{token}&ntb=1"


def test_bing_parser_extra_classes_and_redirect_unwrap():
    from myagent.research.providers import parse_bing_html
    page = f"""<html><body>
    <div class="b_side"><h2><a href="https://junk.example/module">Sponsored Module</a></h2><p>buy things</p></div>
    <ol id="b_results">
      <li class="b_algo b_nWSCEa b_x1"><h2><a href="{_ck('https://example.com/bitcoin-price')}">Bitcoin Price Today</a></h2>
        <div class="b_caption"><p>Bitcoin trades at …</p></div></li>
      <li class="b_algo"><h2><a href="https://www.bing.com/news/apiclick.aspx?ref=FexRss&url=https%3A%2F%2Fnews.example%2Fstory">Markets Steady</a></h2>
        <p>Stocks rose today.</p></li>
    </ol></body></html>""".encode()
    rows = parse_bing_html(page)
    assert [r.title for r in rows] == ["Bitcoin Price Today", "Markets Steady"]
    assert rows[0].url == "https://example.com/bitcoin-price"   # ck unwrapped
    assert rows[1].url == "https://news.example/story"          # apiclick unwrapped
    assert "Bitcoin trades" in rows[0].snippet


def test_clean_url_still_unwraps_ddg_and_rejects_junk():
    from myagent.research.providers import _clean_url
    assert _clean_url("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fex.com%2Fa") == \
        "https://ex.com/a"
    assert _clean_url("javascript:alert(1)") is None
    assert _clean_url("") is None


# ── MCP classify: DDG-shaped search tools are reads ───────────────────────

def test_classify_search_tools_are_reads():
    from myagent.mcp.models import classify_tool
    assert classify_tool("web_search", "duckduckgo_web_search", {})[3] == "ALLOW"
    assert classify_tool("web_search", "search", {})[3] == "ALLOW"
    assert classify_tool("general", "tavily_search", {})[3] == "ALLOW"
    # action words still disqualify, everywhere
    assert classify_tool("web_search", "search_and_delete", {})[3] == "CONFIRM"
    assert classify_tool("email", "send_now", {})[3] == "CONFIRM"
    assert classify_tool("files", "list_files", {})[3] == "ALLOW"   # unchanged


# ── provider sanitizer keeps classified reasons, drops secrets/URLs ───────

def test_sanitizer_preserves_reason_drops_url_and_key():
    from myagent.errors import ProviderError, ProviderUnavailable
    from myagent.providers.router import _sanitize_provider_error
    ok = _sanitize_provider_error(
        "openai-compat",
        ProviderUnavailable("openai-compat request failed — DNS lookup failed (name could not be resolved)"))
    assert "DNS lookup failed" in str(ok)
    leak = _sanitize_provider_error(
        "openai-compat",
        ProviderUnavailable("openai-compat unavailable (URLError: <urlopen error https://api.example.com/v1?api_key=abc123>)"))
    assert str(leak) == "openai-compat unavailable"
    budget = _sanitize_provider_error(
        "gemini",
        ProviderUnavailable("the model call ran out of its time budget (slow or blocked network)"))
    assert "time budget" in str(budget)
    five = _sanitize_provider_error("gemini", ProviderError("gemini service error (HTTP 503)"))
    assert "503" in str(five)


# ── memory extraction backoff ──────────────────────────────────────────────

class _Mgr:
    def __init__(self):
        self.saved = []

    def store_automatic(self, text, kind="fact"):
        self.saved.append(text)


class _Completion:
    text = "[]"


def test_extraction_backs_off_after_failure():
    from myagent.memory import extract as ex
    calls = []

    async def failing(messages):
        calls.append(1)
        raise RuntimeError("provider down")

    async def succeeding(messages):
        calls.append(1)
        return _Completion()

    prefs = {"automatic": True, "categories": ["semantic"]}
    mgr = _Mgr()
    ex._fail_streak = 0          # other suites' failing-provider tests
    ex._backoff_until = 0.0      # may have armed the cooldown first
    try:
        assert asyncio.run(ex.extract_and_store(mgr, failing, "my home town is Khulna", prefs)) == 0
        assert asyncio.run(ex.extract_and_store(mgr, failing, "my home town is Khulna", prefs)) == 0
        assert len(calls) == 1                      # second run never reached the provider
        ex._backoff_until = 0.0                     # window over: try again
        assert asyncio.run(ex.extract_and_store(mgr, succeeding, "my home town is Khulna", prefs)) == 0
        assert len(calls) == 2 and ex._fail_streak == 0   # success resets the streak
    finally:
        ex._fail_streak = 0
        ex._backoff_until = 0.0


# ── relative paths + OneDrive roots ────────────────────────────────────────

def test_relative_write_path_anchors_to_documents(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from myagent.policy.policy import PolicyEngine
    from myagent.tools.executor import Executor
    ex = Executor(engine=PolicyEngine(), trash_dir=tmp_path / "trash")
    ev = ex.execute("write_file", {"path": "notes/hello.txt", "content": "hi"})
    assert ev.ok
    assert (tmp_path / "Documents" / "notes" / "hello.txt").read_text() == "hi"


def test_onedrive_roots_added_when_present(tmp_path):
    from myagent.policy.policy import default_allow_roots, path_allowed
    desk = tmp_path / "OneDrive" / "Desktop"
    desk.mkdir(parents=True)
    roots = default_allow_roots(home=tmp_path)
    assert desk.resolve() in roots
    assert path_allowed(str(desk / "a.txt"), roots)
    (tmp_path / "OneDrive" / "Desktop").rename(tmp_path / "OneDrive" / "Gone")
    assert (tmp_path / "OneDrive" / "Desktop").resolve() not in \
        default_allow_roots(home=tmp_path)


# ── executor route diagnostics ─────────────────────────────────────────────

class _NoSearchMcp:
    def preferred_search_tool(self):
        return None


def test_route_declines_are_logged(tmp_path, monkeypatch, caplog):
    from myagent.policy.policy import PolicyEngine
    from myagent.tools import executor as exmod
    from myagent.tools.executor import Executor
    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path,)),
                  trash_dir=tmp_path / "trash")
    ex.mcp = _NoSearchMcp()
    monkeypatch.setitem(exmod.TOOLS, "search_web",
                        lambda _e, a: {"query": a["query"], "results": []})
    with caplog.at_level(logging.INFO, logger="aura.executor"):
        ev = ex.execute("search_web", {"query": "dhaka"})
    assert ev.verb == "search_web"
    assert "no ALLOW-class MCP search tool" in caplog.text


# ── pins ───────────────────────────────────────────────────────────────────

def test_wiring_pins():
    prov = _read("runtime/myagent/research/providers.py")
    assert "_BING_START" in prov and "def _unwrap_bing" in prov
    assert "_BING_ITEM" not in prov
    router = _read("runtime/myagent/providers/router.py")
    assert "def _net_reason" in router and "_message_safe" in router
    assert "get_weather ONCE" in router
    ext = _read("runtime/myagent/memory/extract.py")
    assert "_backoff_until" in ext and "backing off" in ext
    models = _read("runtime/myagent/mcp/models.py")
    assert "duckduckgo" in models and "_action_words" in models
    policy = _read("runtime/myagent/policy/policy.py")
    assert "OneDrive" in policy and "allowed: your Documents" in policy
    executor = _read("runtime/myagent/tools/executor.py")
    assert '"Documents" / _v' in executor
