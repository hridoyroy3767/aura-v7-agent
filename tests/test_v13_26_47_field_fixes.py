"""v13.26.47 — field-log round 2 (HP session 2027-01-02_160858, v13.26.46).

What the log proved:
1. MCP auto-search ENGAGED (the .46 classify fix worked) but every call
   died: the DuckDuckGo server itself answers isError "Failed to get the
   VQD" (DDG bot-protection) — and our fallback warning discarded the
   exception text, so five identical "died mid-call (disconnect?)" lines
   told the user nothing. The warning now names the failure, and a tool
   that fails twice running is sidelined by a breaker instead of being
   re-selected for every search.
2. Bing still won searches with junk (TLauncher/File Explorer for bitcoin
   queries): a degraded page without the results list fed the whole-page
   module fallback, and the race took the first rows from anybody. The
   fallback is gone and the race discards unrelated row sets.
3. Vision burned 35–104 s per click with all providers dead (402/429):
   a per-provider circuit breaker + 35 s describe budget now fail fast
   into the OCR fallback.
4. Windows: open_app's 8 s activation budget was capped at ~0.3 s by the
   retry count, and windows_input enumerated via pygetwindow, which
   returned ZERO windows inside the frozen sidecar ("open windows: []")
   while list_windows (ctypes) saw them fine. Poll-to-deadline now, and
   windows_input enumerates through WindowManager like everything else.
   token 'systemsettings' never matches a "Settings" title — mapped.
5. Executor path anchoring was blanket: open_folder("Documents") became
   ~/Documents/Documents. Anchoring is scoped to FILE/DEST verbs; bare
   folder names map to the real user folders.
6. Memory extraction fired 6 concurrent dead-chain runs in 3 s (all
   passed the backoff check before the first failure armed it) — now
   single-flight.
7. mcp_resource with server='default' died twice; an unresolved ref now
   resolves to the only configured server or errors listing them.
"""
from __future__ import annotations

import asyncio
import logging
import pathlib
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── 2. Bing: no whole-page fallback; race relevance guard ─────────────────

def test_bing_junk_page_yields_no_rows():
    from myagent.research.providers import parse_bing_html
    page = """<html><body>
    <div class="module"><h2><a href="https://tlauncher.org/">TLauncher — Download</a></h2><p>mods</p></div>
    <div><h2><a href="https://support.microsoft.com/file-explorer">File Explorer Help</a></h2><p>help</p></div>
    </body></html>""".encode()
    assert parse_bing_html(page) == []


def test_rows_plausible_guard():
    from myagent.research.providers import SearchResult, _rows_plausible
    junk = [SearchResult(url="https://tlauncher.org/", title="TLauncher Download",
                         snippet="Minecraft launcher", published=None)]
    good = [SearchResult(url="https://coinmarketcap.com/btc", title="Bitcoin price today",
                         snippet="BTC USD live", published=None)]
    assert _rows_plausible(good, "bitcoin price today") is True
    assert _rows_plausible(junk, "bitcoin price today") is False
    assert _rows_plausible(junk, "বিটকয়েন দাম") is True      # no latin tokens: guard off


def test_race_discards_unrelated_winner():
    from myagent.research.providers import SearchResult, _race_search
    junk = [SearchResult(url="https://tlauncher.org/", title="TLauncher",
                         snippet="minecraft", published=None)]
    good = [SearchResult(url="https://example.com/btc", title="Bitcoin price",
                         snippet="btc usd", published=None)]

    def slow_good():
        time.sleep(0.05)
        return good

    rows, winner, errors = _race_search(
        [("bing", lambda: junk), ("wikipedia", slow_good)],
        max_results=8, wait_s=5.0, query="bitcoin price")
    assert winner == "wikipedia" and rows == good
    assert any("unrelated" in e for e in errors)

    rows, winner, errors = _race_search(
        [("bing", lambda: junk)], max_results=8, wait_s=5.0, query="bitcoin price")
    assert rows == [] and winner is None
    assert any("unrelated" in e for e in errors)


# ── 4. windows: poll-to-deadline + _app token + windows_input enumeration ─

class _LateApi:
    """Window appears only after several enumerations (cold start)."""
    def __init__(self):
        self.calls = 0
        self.fg = 0
        self.windows = [{"hwnd": 42, "pid": 7, "title": "YouTube - Google Chrome",
                         "class": "Chrome_WidgetWin_1", "visible": True, "iconic": False}]

    def enum_windows(self):
        self.calls += 1
        return [dict(w) for w in self.windows] if self.calls >= 6 else []

    def get_foreground(self):
        return self.fg

    def is_window(self, h):
        return h == 42

    def show_window(self, h, cmd):
        pass

    def set_foreground(self, h):
        self.fg = h
        return True

    def bring_to_top(self, h):
        return True

    def switch_to(self, h):
        pass

    def get_window_rect(self, h):
        return (0, 0, 1200, 800)


def test_activate_polls_until_deadline_not_retry_count():
    from myagent.tools.window_manager import WindowManager
    r = WindowManager(api=_LateApi()).activate(token="chrome", timeout=5.0, retries=0)
    assert r["success"] is True and r["window_found"] is True


def test_systemsettings_token_maps_to_settings():
    from myagent.tools.apps import WindowsLauncher
    tok = WindowsLauncher._app_title_token(r"C:\Windows\System32\SystemSettings.exe", "settings")
    assert tok == "settings"


def test_windows_input_match_uses_window_manager(monkeypatch):
    from myagent.errors import ToolFailed
    from myagent.tools import windows_input

    class _Api:
        def get_window_rect(self, h):
            return (100, 50, 800, 600)

        def close_window(self, h):
            return True

        def set_window_pos(self, *a):
            pass

    class _FakeWM:
        def _require(self):
            return _Api()

        def enumerate_windows(self):
            return [{"hwnd": 9, "pid": 5, "title": "YouTube - Google Chrome",
                     "class": "Chrome_WidgetWin_1", "visible": True, "iconic": False},
                    {"hwnd": 10, "pid": 6, "title": "Settings", "class": "ApplicationFrameWindow",
                     "visible": True, "iconic": False}]

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _FakeWM)
    backend = windows_input.WindowsInputBackend()
    w = backend._match("chrome")
    assert w.title == "YouTube - Google Chrome" and w.processID == 5
    assert w.left == 100 and w.width == 800
    with pytest.raises(ToolFailed, match="open windows"):
        backend._match("no-such-window-xyz")


# ── 1. MCP: fallback warning names the failure; breaker; default server ───

def _mtool(server_id="s1", name="duckduckgo_web_search", category="web_search",
           server_name="DuckDuckGo"):
    from myagent.mcp.models import ToolDef
    return ToolDef(
        server_id=server_id, server_name=server_name, category=category, name=name,
        description="search", verb=f"mcp__{server_name.casefold()}__{name.casefold()}",
        verdict="ALLOW", risk_class="R0", read_only=True,
        input_schema={"type": "object",
                      "properties": {"query": {"type": "string"},
                                     "count": {"type": "number"}},
                      "required": ["query"]})


class _FlakyMcp:
    def __init__(self, tool):
        self._tool = tool

    def preferred_search_tool(self):
        return self._tool

    def handler_for(self, verb):
        def handler(_ex, args):
            raise RuntimeError("MCP tool 'duckduckgo_web_search' failed: "
                               "Error: Failed to get the VQD for query")
        return handler


def test_mcp_fallback_warning_names_the_error(tmp_path, monkeypatch, caplog):
    from myagent.policy.policy import PolicyEngine
    from myagent.tools import executor as exmod
    from myagent.tools.executor import Executor
    tool = _mtool()
    eng = PolicyEngine(allow_roots=(tmp_path,))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    ex.mcp = _FlakyMcp(tool)
    eng.registry[tool.verb] = tool.planner_entry()
    monkeypatch.setitem(exmod.TOOLS, "search_web",
                        lambda _e, a: {"query": a["query"], "results": []})
    with caplog.at_level(logging.WARNING, logger="aura.executor"):
        ev = ex.execute("search_web", {"query": "bitcoin price"})
    assert ev.ok and ev.verb == "search_web"
    assert "VQD" in caplog.text                       # the real cause survives
    assert "builtin search_web fallback" in caplog.text


class _StubClient:
    def __init__(self):
        self.mode = "fail"
        self.calls = 0

    def call_tool(self, name, arguments, timeout=30.0):
        self.calls += 1
        if self.mode == "fail":
            from myagent.errors import ToolFailed
            raise ToolFailed("Error: Failed to get the VQD for query")
        return {"content": [{"type": "text", "text": "result"}]}


def _manager_with_ddg(tmp_path):
    from myagent.mcp.manager import McpManager, _Conn
    from myagent.mcp.models import ServerConfig
    mgr = McpManager(home=tmp_path)
    cfg = ServerConfig(name="DuckDuckGo Search", category="web_search")
    mgr._servers["s1"] = cfg
    stub = _StubClient()
    mgr._conns["s1"] = _Conn(client=stub, tools=[_mtool()])
    return mgr, stub


def test_search_breaker_sidelining_after_repeat_failures(tmp_path):
    from myagent.errors import ToolFailed
    mgr, stub = _manager_with_ddg(tmp_path)
    assert mgr.preferred_search_tool() is not None
    for _ in range(2):
        with pytest.raises(ToolFailed):
            mgr.call_tool("s1", "duckduckgo_web_search", {"query": "x"})
    assert mgr.preferred_search_tool() is None        # breaker open
    stub.mode = "ok"
    mgr.call_tool("s1", "duckduckgo_web_search", {"query": "x"})
    assert mgr.preferred_search_tool() is not None    # success resets


def test_resolve_server_or_default(tmp_path):
    from myagent.errors import ToolFailed
    from myagent.mcp.models import ServerConfig
    mgr, _stub = _manager_with_ddg(tmp_path)
    assert mgr.resolve_server_or_default("default").name == "DuckDuckGo Search"
    assert mgr.resolve_server_or_default("").name == "DuckDuckGo Search"
    mgr._servers["s2"] = ServerConfig(name="Files MCP", category="files")
    with pytest.raises(ToolFailed, match="DuckDuckGo Search"):
        mgr.resolve_server_or_default("default")      # ambiguous: lists servers


# ── 3. vision breaker ──────────────────────────────────────────────────────

class _DeadVision:
    name = "openrouter-compat"

    def __init__(self):
        self.calls = 0

    def configured(self):
        return True

    def describe_image(self, png, prompt):
        self.calls += 1
        from myagent.errors import ProviderUnavailable
        raise ProviderUnavailable("openrouter-compat request rejected (HTTP 402)")


def test_vision_breaker_fails_fast_after_402():
    from myagent.errors import ProviderUnavailable
    from myagent.providers import router as rmod
    fake = _DeadVision()
    chain = object.__new__(rmod.Router)
    chain.providers = [fake]
    try:
        with pytest.raises(ProviderUnavailable):
            chain._describe_image_chain(b"png", "describe")
        assert fake.calls == 1
        with pytest.raises(ProviderUnavailable) as ei:
            chain._describe_image_chain(b"png", "describe")
        assert fake.calls == 1                        # breaker: not retried
        assert "cooling down" in str(ei.value)
    finally:
        rmod._vision_cooldown.clear()


# ── 5. executor anchoring scope ────────────────────────────────────────────

def test_open_folder_bare_name_and_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    from myagent.policy.policy import PolicyEngine
    from myagent.tools import executor as exmod
    from myagent.tools.executor import Executor
    seen = {}

    def capture(_e, a):
        seen.update(a)
        return {"opened": a.get("path")}

    monkeypatch.setitem(exmod.TOOLS, "open_folder", capture)
    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path,)),
                  trash_dir=tmp_path / "trash")
    ex.execute("open_folder", {"path": "Documents"})
    assert seen["path"] == str(tmp_path / "Documents")   # bare name → real folder
    ex.execute("open_folder", {"path": "docs/notes"})
    assert seen["path"] == "docs/notes"                  # not a file verb: untouched


# ── 6. extraction single-flight ────────────────────────────────────────────

def test_extraction_single_flight(tmp_path, monkeypatch):
    from myagent.memory import extract as ex

    async def slow_fail(messages):
        await asyncio.sleep(0.05)
        raise RuntimeError("provider down")

    class _Mgr:
        def store_automatic(self, text, kind="fact"):
            pass

    prefs = {"automatic": True, "categories": ["semantic"]}
    ex._fail_streak = 0
    ex._backoff_until = 0.0
    ex._inflight = False
    calls = []

    async def counting(messages):
        calls.append(1)
        return await slow_fail(messages)

    try:
        async def both():
            return await asyncio.gather(
                ex.extract_and_store(_Mgr(), counting, "my home town is Khulna", prefs),
                ex.extract_and_store(_Mgr(), counting, "my office is in Dhaka", prefs),
            )
        asyncio.run(both())
        assert len(calls) == 1                        # second caller skipped in-flight
    finally:
        ex._fail_streak = 0
        ex._backoff_until = 0.0
        ex._inflight = False


# ── pins ───────────────────────────────────────────────────────────────────

def test_wiring_pins_47():
    prov = _read("runtime/myagent/research/providers.py")
    assert "unrelated rows (discarded)" in prov and "_rows_plausible" in prov
    assert "NO whole-page fallback" in prov
    wm = _read("runtime/myagent/tools/window_manager.py")
    assert "poll until the DEADLINE" in wm and "def set_window_pos" in wm
    wi = _read("runtime/myagent/tools/windows_input.py")
    assert "class _Win" in wi and "pygetwindow" not in wi.split("class _Win")[0].split("def _match")[0][-200:]
    exe = _read("runtime/myagent/tools/executor.py")
    assert "call failed (%s)" in exe and "_fileish" in exe
    mgr = _read("runtime/myagent/mcp/manager.py")
    assert "_call_streak" in mgr and "resolve_server_or_default" in mgr
    router = _read("runtime/myagent/providers/router.py")
    assert "_vision_skip" in router and "_VISION_BUDGET_S = 35.0" in router
    ext = _read("runtime/myagent/memory/extract.py")
    assert "_inflight" in ext
    apps = _read("runtime/myagent/tools/apps.py")
    assert '"systemsettings": "settings"' in apps
