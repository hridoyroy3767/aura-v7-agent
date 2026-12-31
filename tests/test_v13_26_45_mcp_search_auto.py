"""v13.26.45 — automatic MCP search preference.

When a connected MCP server offers an ALLOW-class search tool, a generic
builtin search step (search_web / get_latest_news) runs THERE instead —
chat and voice both land in Executor.execute, so one redirect covers
both. The user never has to say "search with the DuckDuckGo MCP".
Policy still judges the MCP verb (CONFIRM tools are never routed);
disconnecting the server restores the builtin instantly.
"""
from __future__ import annotations

import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _tool(server="DuckDuckGo", name="duckduckgo_web_search",
          verb="mcp__duckduckgo__duckduckgo_web_search",
          category="web_search", verdict="ALLOW", schema=None):
    from myagent.mcp.models import ToolDef
    return ToolDef(
        server_id="s1", server_name=server, category=category, name=name,
        description="search", verb=verb, verdict=verdict,
        risk_class="R0" if verdict == "ALLOW" else "R2",
        read_only=(verdict == "ALLOW"),
        input_schema=schema if schema is not None else {
            "type": "object",
            "properties": {"query": {"type": "string"},
                           "max_results": {"type": "integer"}},
            "required": ["query"],
        })


# ── manager selection ──────────────────────────────────────────────────────

def test_preferred_search_tool_picks_duckduckgo(tmp_path):
    from myagent.mcp.manager import McpManager, _Conn
    mgr = McpManager(home=tmp_path)
    mgr._conns["a"] = _Conn(client=None, tools=[
        _tool(server="Alpha", name="alpha_search", verb="mcp__alpha__alpha_search")])
    mgr._conns["b"] = _Conn(client=None, tools=[_tool()])
    got = mgr.preferred_search_tool()
    assert got is not None
    assert got.verb == "mcp__duckduckgo__duckduckgo_web_search"


def test_preferred_search_tool_skips_confirm_and_nonsearch(tmp_path):
    from myagent.mcp.manager import McpManager, _Conn
    mgr = McpManager(home=tmp_path)
    mgr._conns["c"] = _Conn(client=None, tools=[
        _tool(server="X", name="x_search", verb="mcp__x__x_search", verdict="CONFIRM")])
    assert mgr.preferred_search_tool() is None      # never around its card
    mgr._conns = {"d": _Conn(client=None, tools=[
        _tool(server="Files", name="list_files", verb="mcp__files__list_files",
              category="files")])}
    assert mgr.preferred_search_tool() is None      # not a search tool


# ── arg mapping ────────────────────────────────────────────────────────────

def test_map_args_query_and_count_aliases():
    from myagent.tools.executor import _map_mcp_search_args
    t = _tool()
    assert _map_mcp_search_args(t, {"query": "dhaka", "max_results": 5}) == \
        {"query": "dhaka", "max_results": 5}
    t2 = _tool(schema={"type": "object",
                       "properties": {"q": {"type": "string"}, "count": {"type": "integer"}},
                       "required": ["q"]})
    assert _map_mcp_search_args(t2, {"query": "dhaka", "max_results": 5}) == \
        {"q": "dhaka", "count": 5}
    # news topic feeds the same query slot
    assert _map_mcp_search_args(t, {"topic": "cricket"}) == {"query": "cricket"}


def test_map_args_refuses_unmappable():
    from myagent.tools.executor import _map_mcp_search_args
    t = _tool()
    assert _map_mcp_search_args(t, {}) is None                       # no query
    t2 = _tool(schema={"type": "object",
                       "properties": {"engine_id": {"type": "string"}},
                       "required": ["engine_id", "query"]})
    assert _map_mcp_search_args(t2, {"query": "x"}) is None          # required unfilled
    t3 = _tool(schema={})
    assert _map_mcp_search_args(t3, {"query": "x"}) is None          # no schema, no guess


# ── result normalization ───────────────────────────────────────────────────

def test_normalize_json_text_rows():
    from myagent.tools.executor import _normalize_mcp_search
    tool = _tool()
    text = json.dumps([{"title": "T1", "url": "https://a", "snippet": "S1"},
                       {"name": "T2", "link": "https://b", "description": "S2"}])
    out = _normalize_mcp_search({"result": {"text": text}}, "dhaka", tool)
    assert out["query"] == "dhaka" and out["via_mcp"] == tool.verb
    assert out["results"][0] == {"title": "T1", "url": "https://a", "snippet": "S1"}
    assert out["results"][1]["url"] == "https://b"


def test_normalize_structured_and_plain_text():
    from myagent.tools.executor import _normalize_mcp_search
    tool = _tool()
    out = _normalize_mcp_search(
        {"result": {"results": [{"title": "A", "url": "u", "abstract": "ab"}]}},
        "q", tool)
    assert out["results"][0]["snippet"] == "ab"
    out = _normalize_mcp_search({"result": {"text": "just some prose answer"}},
                                "q", tool)
    assert out["results"][0]["snippet"] == "just some prose answer"
    assert out["results"][0]["url"] == ""


# ── executor end-to-end ────────────────────────────────────────────────────

class _FakeMcp:
    def __init__(self, tool, text):
        self._tool, self._text, self.calls = tool, text, []

    def preferred_search_tool(self):
        return self._tool

    def handler_for(self, verb):
        if self._tool is None or verb != self._tool.verb:
            return None

        def handler(_ex, args):
            self.calls.append(dict(args))
            return {"server": "s1", "tool": self._tool.name,
                    "result": {"text": self._text}}
        return handler


def _executor(tmp_path, mcp):
    from myagent.policy.policy import PolicyEngine
    from myagent.tools.executor import Executor
    eng = PolicyEngine(allow_roots=(tmp_path,))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    ex.mcp = mcp
    return ex


def test_search_web_routes_to_mcp_automatically(tmp_path):
    tool = _tool()
    text = json.dumps([{"title": "News", "url": "https://n", "snippet": "s"}])
    fake = _FakeMcp(tool, text)
    ex = _executor(tmp_path, fake)
    ex.engine.registry[tool.verb] = tool.planner_entry()
    ev = ex.execute("search_web", {"query": "dhaka news", "max_results": 3})
    assert fake.calls == [{"query": "dhaka news", "max_results": 3}]
    assert ev.verb == tool.verb
    assert ev.data["via_mcp"] == tool.verb
    assert ev.data["results"][0]["title"] == "News"
    assert ev.ok


def test_no_mcp_search_keeps_builtin(tmp_path, monkeypatch):
    from myagent.tools import executor as exmod
    fake = _FakeMcp(_tool(verdict="CONFIRM"), "unused")   # preferred returns it here…
    fake.preferred_search_tool = lambda: None              # …manager filter keeps it out
    ex = _executor(tmp_path, fake)
    monkeypatch.setitem(exmod.TOOLS, "search_web",
                        lambda _e, a: {"query": a["query"], "results": []})
    ev = ex.execute("search_web", {"query": "dhaka"})
    assert ev.verb == "search_web"
    assert "via_mcp" not in ev.data
    assert fake.calls == []


def test_get_latest_news_also_routes(tmp_path):
    tool = _tool()
    fake = _FakeMcp(tool, json.dumps([{"title": "N", "url": "u", "snippet": "s"}]))
    ex = _executor(tmp_path, fake)
    ex.engine.registry[tool.verb] = tool.planner_entry()
    ev = ex.execute("get_latest_news", {"topic": "cricket", "max_results": 2})
    assert fake.calls == [{"query": "cricket", "max_results": 2}]
    assert ev.data["via_mcp"] == tool.verb


# ── pins ───────────────────────────────────────────────────────────────────

def test_wiring_pins():
    ex = _read("runtime/myagent/tools/executor.py")
    assert "def _mcp_search_route" in ex and '"via_mcp"' in ex
    assert "automatic search preference" in ex
    mgr = _read("runtime/myagent/mcp/manager.py")
    assert "def preferred_search_tool" in mgr and "def _is_search_tool" in mgr
    rt = _read("runtime/myagent/runtime.py")
    assert "executor.execute(" in rt      # chat + voice share this entry
