"""MCP Phase 1 — Universal MCP Client Manager core.

Real transports, no mocks of the thing under test: an in-process HTTP MCP
server answers real JSON-RPC over real sockets (JSON + SSE), and a real
subprocess speaks line-delimited JSON-RPC over stdio pipes. The doubles are
the SERVERS (the external world); the manager, client, policy, executor and
verifier under test are the real code.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from myagent.errors import ToolFailed
from myagent.mcp.client import McpError, _resolve_argv
from myagent.mcp.manager import McpManager
from myagent.mcp.models import ServerConfig, classify_tool, mcp_verb

TOOLS = [
    {"name": "search_web", "description": "Search the live web",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string"}},
                     "required": ["query"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "send_message", "description": "Post a public message",
     "inputSchema": {"type": "object",
                     "properties": {"text": {"type": "string"}},
                     "required": ["text"]},
     "annotations": {"destructiveHint": True}},
    {"name": "explode", "description": "Always reports an error",
     "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silence test server
        pass

    def _reply(self, code: int, payload: dict, ctype="application/json") -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 — stdlib hook name
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            msg = json.loads(raw or b"{}")
        except ValueError:
            msg = {}
        method, mid = msg.get("method"), msg.get("id")

        if self.path == "/needs-auth" and self.headers.get("X-Key") != "right":
            self._reply(401, {"error": "unauthorized"})
            return

        if method == "initialize":
            result = {"protocolVersion": "2025-03-26",
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "fake-search", "version": "9"}}
        elif method == "notifications/initialized":
            self._reply(202, {})
            return
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "resources/list":
            result = {"resources": [{"uri": "fake://feed", "name": "Feed",
                                     "description": "The demo feed",
                                     "mimeType": "text/plain"}]}
        elif method == "resources/read":
            uri = (msg.get("params") or {}).get("uri")
            if uri == "fake://feed":
                result = {"contents": [{"uri": uri, "mimeType": "text/plain",
                                        "text": "feed-body-123"}]}
            else:
                self._reply(200, {"jsonrpc": "2.0", "id": mid,
                                  "error": {"code": -32002,
                                            "message": f"resource not found: {uri}"}})
                return
        elif method == "prompts/list":
            result = {"prompts": []}
        elif method == "tools/call":
            name = (msg.get("params") or {}).get("name")
            if name == "explode":
                result = {"isError": True,
                          "content": [{"type": "text", "text": "kaboom"}]}
            elif name == "search_web":
                result = {"structuredContent": {"hits": [
                    {"title": "Dhaka weather", "url": "https://example.test/w"}]},
                    "content": []}
            else:
                result = {"content": [{"type": "text", "text": f"did {name}"}]}
        else:
            self._reply(200, {"jsonrpc": "2.0", "id": mid,
                              "error": {"code": -32601, "message": "no such method"}})
            return

        payload = {"jsonrpc": "2.0", "id": mid, "result": result}
        if self.path == "/sse":
            body = ("event: message\ndata: " + json.dumps(payload) + "\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._reply(200, payload)


@pytest.fixture()
def fake_mcp():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture()
def manager(tmp_path):
    return McpManager(home=tmp_path)


# ── models ────────────────────────────────────────────────────────────────

def test_classify_read_hint_is_allow():
    assert classify_tool("web_search", "search_web", {"readOnlyHint": True}) == \
        (True, False, "R0", "ALLOW")


def test_classify_destructive_is_confirm_even_with_read_name():
    assert classify_tool("email", "send_now", {"destructiveHint": True}) == \
        (False, True, "R2", "CONFIRM")


def test_classify_heuristic_and_category_default():
    assert classify_tool("files", "list_files", {})[3] == "ALLOW"      # read-shaped
    assert classify_tool("files", "list_files", {"readOnlyHint": False})[3] == "CONFIRM"
    assert classify_tool("database", "run_query", {})[3] == "CONFIRM"  # not provably read
    assert classify_tool("database", "query_rows", {})[3] == "ALLOW"


def test_server_config_validation():
    with pytest.raises(ValueError, match="command"):
        ServerConfig.from_dict({"name": "x", "category": "web_search"})
    with pytest.raises(ValueError, match="url"):
        ServerConfig.from_dict({"name": "x", "category": "web_search",
                                "transport": "http", "url": "ftp://no"})
    with pytest.raises(ValueError, match="category"):
        ServerConfig.from_dict({"name": "x", "category": "games", "command": "true"})
    cfg = ServerConfig.from_dict({"name": " ok ", "category": "email",
                                  "transport": "http", "url": "https://m.example.test"})
    assert cfg.name == "ok" and cfg.enabled is True


def test_public_dict_redacts_literal_secrets():
    cfg = ServerConfig.from_dict({
        "name": "s", "category": "web_search", "transport": "http",
        "url": "https://m.example.test",
        "headers": {"Authorization": "Bearer literal-token-123", "X-Ref": "$secret:ABC"},
        "env": {"PLAIN": "visible", "MY_API_KEY": "sk-live-999"}})
    pub = cfg.public_dict()
    assert pub["headers"]["Authorization"] == "$secret:REDACTED"
    assert pub["headers"]["X-Ref"] == "$secret:ABC"
    assert pub["env"]["PLAIN"] == "visible"
    assert pub["env"]["MY_API_KEY"] == "$secret:REDACTED"


def test_mcp_verb_shape_and_collision():
    taken: set[str] = set()
    v1 = mcp_verb("Fake Search Server", "search_web", taken)
    taken.add(v1)
    v2 = mcp_verb("Fake Search Server", "search_web", taken)
    pat = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
    assert pat.match(v1) and pat.match(v2) and v1 != v2
    assert v1 == "mcp__fake_search__search_web"


# ── HTTP transport + discovery ────────────────────────────────────────────

def test_http_discovery_registers_verbs_and_verdicts(fake_mcp, manager, tmp_path):
    events: list[tuple[str, bool]] = []
    manager.set_bridge(lambda cfg, tools, added: events.append((cfg.name, added)))
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    assert view["state"] == "connected"
    assert view["server_info"]["name"] == "fake-search"
    assert view["resources"] == 1 and view["prompts"] == 0
    by_name = {t["name"]: t for t in view["tools"]}
    assert by_name["search_web"]["verb"] == "mcp__fake_search__search_web"
    assert by_name["search_web"]["verdict"] == "ALLOW"
    assert by_name["search_web"]["risk_class"] == "R0"
    assert by_name["send_message"]["verdict"] == "CONFIRM"
    assert events == [("Fake Search", True)]
    manager.disconnect(view["id"])
    assert events[-1] == ("Fake Search", False)


def test_http_call_shapes_and_audit(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    out = manager.call_tool(sid, "search_web", {"query": "dhaka weather"})
    assert out["hits"][0]["title"] == "Dhaka weather"
    out2 = manager.call_tool(sid, "send_message", {"text": "hello"})
    assert out2 == {"text": "did send_message"}
    payload = manager.status_payload()
    assert [a["tool"] for a in payload["recent_activity"]] == ["search_web", "send_message"]
    assert all(a["ok"] for a in payload["recent_activity"])


def test_http_tool_error_is_honest_and_audited(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    with pytest.raises(ToolFailed, match="kaboom"):
        manager.call_tool(view["id"], "explode", {})
    last = manager.status_payload()["recent_activity"][-1]
    assert last["ok"] is False and "kaboom" in last["error"]


def test_http_sse_response_connects(fake_mcp, manager):
    view = manager.add_server({"name": "SSE Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp + "/sse"},
                              connect=True)
    assert view["state"] == "connected"
    assert {t["name"] for t in view["tools"]} == {"search_web", "send_message", "explode"}


def test_http_auth_failure_is_named(fake_mcp, manager):
    with pytest.raises(McpError, match="401|credentials"):
        manager.add_server({"name": "Locked", "category": "web_search",
                            "transport": "http", "url": fake_mcp + "/needs-auth",
                            "headers": {"X-Key": "wrong"}}, connect=True)
    view = manager.status_payload()["servers"][0]
    assert view["state"] == "error" and "401" in view["last_error"]


def test_secret_ref_resolves_from_env(fake_mcp, manager, monkeypatch):
    monkeypatch.setenv("AURA_MCP_SECRET_TESTKEY", "right")
    view = manager.add_server({"name": "Locked", "category": "web_search",
                               "transport": "http", "url": fake_mcp + "/needs-auth",
                               "headers": {"X-Key": "$secret:TESTKEY"}}, connect=True)
    assert view["state"] == "connected"


def test_literal_secret_stashed_never_persisted(fake_mcp, manager, tmp_path):
    view = manager.add_server({"name": "Locked", "category": "web_search",
                               "transport": "http", "url": fake_mcp + "/needs-auth",
                               "headers": {"X-Key": "right"}}, connect=True)
    assert view["state"] == "connected"          # resolved from the stash this run
    stored = (tmp_path / "mcp_servers.json").read_text(encoding="utf-8")
    assert '"right"' not in stored               # the literal key never lands in config
    secrets = json.loads((tmp_path / "mcp_secrets.json").read_text(encoding="utf-8"))
    assert "right" in secrets.values()
    pub = manager.export_server(view["id"])
    assert pub["headers"]["X-Key"].startswith("$secret:")
    # a fresh manager (app restart) reconnects from the stash alone
    manager2 = McpManager(home=tmp_path)
    assert manager2.connect(view["id"])["state"] == "connected"


# ── permissions ───────────────────────────────────────────────────────────

def test_read_only_mode_blocks_mutations_only(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    manager.configure(sid, read_only=True)
    assert manager.call_tool(sid, "search_web", {"query": "x"})["hits"]
    with pytest.raises(ToolFailed, match="read-only"):
        manager.call_tool(sid, "send_message", {"text": "hi"})
    last = manager.status_payload()["recent_activity"][-1]
    assert last["ok"] is False and "read-only" in last["error"]


def test_disconnected_and_unknown_calls_fail_loudly(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    manager.disconnect(sid)
    with pytest.raises(ToolFailed, match="not connected"):
        manager.call_tool(sid, "search_web", {"query": "x"})
    with pytest.raises(ToolFailed, match="no MCP server"):
        manager.call_tool("nope", "search_web", {})


def test_missing_secret_ref_is_named(fake_mcp, manager, monkeypatch):
    monkeypatch.delenv("AURA_MCP_SECRET_NOPE", raising=False)
    with pytest.raises(McpError, match="NOPE"):
        manager.add_server({"name": "Locked", "category": "web_search",
                            "transport": "http", "url": fake_mcp + "/needs-auth",
                            "headers": {"X-Key": "$secret:NOPE"}}, connect=True)


# ── planner / policy / executor / verifier integration ────────────────────

def test_executor_flow_read_allow_confirm_refused(fake_mcp, tmp_path):
    from myagent.policy.policy import PolicyEngine, load_registry
    from myagent.tools.executor import Executor

    registry = load_registry()
    engine = PolicyEngine()
    engine.registry = registry                # the runtime's shared-dict wiring
    mgr = McpManager(home=tmp_path)

    def bridge(cfg, tools, added):
        for tool in tools:
            if added:
                registry[tool.verb] = tool.planner_entry()
            else:
                registry.pop(tool.verb, None)

    mgr.set_bridge(bridge)
    mgr.add_server({"name": "Fake Search", "category": "web_search",
                    "transport": "http", "url": fake_mcp}, connect=True)
    ex = Executor(engine=engine)
    ex.mcp = mgr

    read_verb = "mcp__fake_search__search_web"
    # policy: read-shaped MCP tool is ALLOW outright (user instruction = consent)
    assert engine.decide(read_verb, {"query": "x"}).verdict.name == "ALLOW"
    evidence = ex.execute(read_verb, {"query": "dhaka weather"})
    assert evidence.ok and evidence.data["result"]["hits"][0]["title"] == "Dhaka weather"

    send_verb = "mcp__fake_search__send_message"
    # policy: destructive MCP tool needs the human; untrusted content can never
    assert engine.decide(send_verb, {"text": "hi"}).verdict.name == "CONFIRM"
    assert engine.decide(send_verb, {"text": "hi"},
                         untrusted_source=True).verdict.name == "DENY"
    from myagent.errors import AuraError, Code
    with pytest.raises(AuraError) as excinfo:     # refused before dispatch
        ex.execute(send_verb, {"text": "hi"})
    assert excinfo.value.code == Code.E_POLICY_DENY

    # planner sees the discovered verb with an args spec mentioning its args
    entry = registry[read_verb]
    assert "query*" in entry["argsSpec"] and entry["riskClass"] == "R0"

    # disconnect unregisters: policy DENYs the now-unknown verb again
    sid = mgr.status_payload()["servers"][0]["id"]
    mgr.disconnect(sid)
    assert read_verb not in registry
    assert engine.decide(read_verb, {"query": "x"}).verdict.name == "DENY"


def test_verifier_mcp_branch():
    from myagent.orchestration.verifier import _valid

    good = {"server": "s1", "tool": "search_web", "result": {"hits": []}}
    assert _valid({}, "mcp__s1__search_web", good) is True
    assert _valid({}, "mcp__s1__search_web", {"server": "s1", "tool": "t"}) is False
    assert _valid({}, "mcp__s1__search_web",
                  {"server": "", "tool": "t", "result": {}}) is False


# ── STDIO transport ───────────────────────────────────────────────────────

FAKE_STDIO = '''
import json, sys
out = sys.stdout.buffer
def send(obj):
    out.write((json.dumps(obj, ensure_ascii=False) + "\\n").encode("utf-8"))
    out.flush()
for raw in sys.stdin.buffer:
    line = raw.decode("utf-8").strip()
    if not line:
        continue
    msg = json.loads(line)
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        continue
    if method == "initialize":
        res = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
               "serverInfo": {"name": "fake-stdio", "version": "1"}}
    elif method == "tools/list":
        res = {"tools": [{"name": "echo_search", "description": "Echo a search",
                          "inputSchema": {"type": "object",
                                          "properties": {"q": {"type": "string"}},
                                          "required": ["q"]},
                          "annotations": {"readOnlyHint": True}}]}
    elif method in ("resources/list", "prompts/list"):
        res = {"resources": []} if "resources" in method else {"prompts": []}
    elif method == "tools/call":
        args = (msg.get("params") or {}).get("arguments") or {}
        res = {"content": [{"type": "text", "text": "echo:" + str(args.get("q", ""))}]}
    else:
        send({"jsonrpc": "2.0", "id": mid,
              "error": {"code": -32601, "message": "no such method"}})
        continue
    send({"jsonrpc": "2.0", "id": mid, "result": res})
'''


def test_stdio_roundtrip(tmp_path):
    script = tmp_path / "fake_stdio_server.py"
    script.write_text(FAKE_STDIO, encoding="utf-8")
    mgr = McpManager(home=tmp_path / "home")
    view = mgr.add_server({"name": "Stdio Echo", "category": "web_search",
                           "command": sys.executable, "args": [str(script)]},
                          connect=True)
    assert view["state"] == "connected"
    assert view["server_info"]["name"] == "fake-stdio"
    assert view["tools"][0]["verb"] == "mcp__stdio_echo__echo_search"
    out = mgr.call_tool(view["id"], "echo_search", {"q": "ঢাকা"})
    assert out == {"text": "echo:ঢাকা"}
    mgr.disconnect(view["id"])
    assert mgr.public_server(view["id"])["state"] == "disconnected"


def test_stdio_missing_binary_is_named(tmp_path):
    mgr = McpManager(home=tmp_path)
    with pytest.raises(McpError, match="definitely-not-a-real-binary-aura"):
        mgr.add_server({"name": "Ghost", "category": "files",
                        "command": "definitely-not-a-real-binary-aura"}, connect=True)


# ── Windows batch-shim argv resolution (v13.26.33 field fix) ──────────────
# Node installs `npx` as npx.cmd; CreateProcess/shell=False cannot run it
# (WinError 2 in the field). The resolver wraps .cmd/.bat shims in
# [COMSPEC, "/c", shim, *args] and leaves everything else untouched.
# Tested with fake `which` results so it runs on Linux CI too.

def test_resolve_argv_wraps_npx_cmd_shim():
    fake_which = lambda cmd: r"C:\Program Files\nodejs\npx.cmd"  # noqa: E731
    argv = _resolve_argv("npx", ["-y", "duckduckgo-mcp-server"],
                         _which=fake_which,
                         _comspec=r"C:\Windows\System32\cmd.exe")
    assert argv == [r"C:\Windows\System32\cmd.exe", "/c",
                    r"C:\Program Files\nodejs\npx.cmd",
                    "-y", "duckduckgo-mcp-server"]


def test_resolve_argv_wraps_bat_and_defaults_comspec():
    fake_which = lambda cmd: r"D:\tools\server.bat"  # noqa: E731
    argv = _resolve_argv("server", ["--port", "9"], _which=fake_which,
                         _comspec="cmd.exe")
    assert argv == ["cmd.exe", "/c", r"D:\tools\server.bat", "--port", "9"]


def test_resolve_argv_passes_exe_through():
    fake_which = lambda cmd: r"C:\Users\you\.local\bin\uvx.exe"  # noqa: E731
    assert _resolve_argv("uvx", ["mcp-server-fetch"], _which=fake_which) == \
        [r"C:\Users\you\.local\bin\uvx.exe", "mcp-server-fetch"]


def test_resolve_argv_keeps_unresolved_name_honest():
    # Missing binary: name preserved so Popen raises the named OSError
    # (test_stdio_missing_binary_is_named depends on this shape).
    assert _resolve_argv("definitely-not-a-real-binary-aura", [],
                         _which=lambda cmd: None) == \
        ["definitely-not-a-real-binary-aura"]


# ── persistence / removal ─────────────────────────────────────────────────

def test_persistence_roundtrip_starts_disconnected(fake_mcp, tmp_path):
    mgr = McpManager(home=tmp_path)
    mgr.add_server({"name": "Fake Search", "category": "web_search",
                    "transport": "http", "url": fake_mcp}, connect=True)
    mgr2 = McpManager(home=tmp_path)            # app restart: configs back, sockets not
    servers = mgr2.status_payload()["servers"]
    assert len(servers) == 1
    assert servers[0]["state"] == "disconnected" and servers[0]["tools"] == []
    assert mgr2.connect(servers[0]["id"])["state"] == "connected"


def test_remove_server_disconnects_and_forgets(fake_mcp, manager):
    events: list[bool] = []
    manager.set_bridge(lambda cfg, tools, added: events.append(added))
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    manager.remove_server(sid)
    assert manager.status_payload()["servers"] == []
    assert events == [True, False]
    with pytest.raises(ToolFailed, match="no MCP server"):
        manager.call_tool(sid, "search_web", {})


def test_disable_disconnects_and_blocks_connect(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    manager.configure(sid, enabled=False)
    assert manager.public_server(sid)["state"] == "disconnected"
    with pytest.raises(McpError, match="disabled"):
        manager.connect(sid)
    manager.configure(sid, enabled=True)
    assert manager.connect(sid)["state"] == "connected"


# ── v13.26.31: resources list/read (manager + agent verb) ──────────────────

def test_resource_list_and_read_via_manager(fake_mcp, manager):
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    # discovery payload now carries the URIs (capped, shaped)
    assert view["resource_list"][0]["uri"] == "fake://feed"
    assert view["resource_list"][0]["mimeType"] == "text/plain"
    listed = manager.list_resources(sid)
    assert listed["mode"] == "list" and listed["server"] == "Fake Search"
    assert listed["resources"][0]["uri"] == "fake://feed"
    read = manager.read_resource("Fake Search", "fake://feed")   # by NAME too
    assert read["mode"] == "read" and read["truncated"] is False
    assert read["contents"][0]["text"] == "feed-body-123"
    kinds = {a["tool"] for a in manager.status_payload()["recent_activity"]}
    assert {"resource:list", "resource:read"} <= kinds


def test_resource_errors_are_honest(fake_mcp, manager):
    from myagent.errors import ToolFailed as TF
    view = manager.add_server({"name": "Fake Search", "category": "web_search",
                               "transport": "http", "url": fake_mcp}, connect=True)
    sid = view["id"]
    with pytest.raises(TF, match="not found"):
        manager.read_resource(sid, "fake://missing")
    # v13.26.47: with TWO servers configured a ghost ref errors honestly
    # and lists them (single-server installs resolve by default instead).
    manager.add_server({"name": "Second Fake", "category": "files",
                        "transport": "http", "url": fake_mcp}, connect=True)
    with pytest.raises(TF, match="configured servers"):
        manager.list_resources("Ghost Server")
    manager.disconnect(sid)
    with pytest.raises(TF, match="not connected"):
        manager.list_resources(sid)
    with pytest.raises(TF, match="not connected"):
        manager.read_resource(sid, "fake://feed")


def test_mcp_resource_verb_end_to_end(fake_mcp, tmp_path):
    from myagent.policy.policy import PolicyEngine, load_registry
    from myagent.tools.executor import Executor

    registry = load_registry()
    assert registry["mcp_resource"]["verdict"] == "ALLOW"
    engine = PolicyEngine()
    engine.registry = registry
    mgr = McpManager(home=tmp_path)
    mgr.set_bridge(lambda cfg, tools, added: None)
    mgr.add_server({"name": "Fake Search", "category": "web_search",
                    "transport": "http", "url": fake_mcp}, connect=True)
    ex = Executor(engine=engine)
    ex.mcp = mgr

    listed = ex.execute("mcp_resource", {"server": "Fake Search"})
    assert listed.ok and listed.data["mode"] == "list"
    assert listed.data["resources"][0]["uri"] == "fake://feed"

    read = ex.execute("mcp_resource", {"server": "Fake Search", "uri": "fake://feed"})
    assert read.ok and read.data["mode"] == "read"
    assert read.data["contents"][0]["text"] == "feed-body-123"

    # v13.26.47: an unknown ref resolves to the only configured server.
    ghost = ex.execute("mcp_resource", {"server": "Ghost"})
    assert ghost.ok and ghost.data["mode"] == "list"
