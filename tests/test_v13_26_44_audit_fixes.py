"""v13.26.44 — A-to-Z audit fixes (AUDIT_2026-12-31.md), behavioral + pins.

Covered: real task pause/resume (state machine + runtime gate + contract
43 ops), awaiting-approval cancellation, speaker-gate serialization +
bounded verify payload, model SHA-256 pin + exact size, MCP
tools/list_changed refresh + honest OAuth guidance, planner named-tool
rule, visible boot/poll error states, enrollment through the chosen mic.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── task machine arrows (lock-in for the .44 pause/resume wiring) ─────────

def test_awaiting_approval_is_cancellable():
    # The base machine already allows this arrow; .44 makes the cancel
    # VISIBLE (persisted to the DB row the Tasks page reads) and guards
    # handle_confirm against a terminal task.
    from myagent.task import State, Task
    t = Task("t1")
    for nxt in (State.INTERPRETING, State.PLANNING, State.POLICY_CHECK,
                State.AWAITING_APPROVAL):
        t.to(nxt)
    t.to(State.CANCELLED)
    assert t.state is State.CANCELLED and t.terminal


def test_pause_resume_arrows_exist():
    from myagent.task import State, Task
    t = Task("t2")
    for nxt in (State.INTERPRETING, State.PLANNING, State.POLICY_CHECK,
                State.EXECUTING):
        t.to(nxt)
    t.to(State.PAUSED)
    assert t.needs_human
    t.to(State.EXECUTING)
    t.to(State.VERIFYING)
    t.to(State.COMPLETED)
    assert t.terminal


# ── runtime pause gate (behavioral, stub store) ───────────────────────────

class _FakeStore:
    def __init__(self):
        self.traces: list[str] = []

    def trace(self, tid, step, event, payload=None):
        self.traces.append(event)


def _runtime_stub():
    from myagent.runtime import Runtime
    rt = Runtime.__new__(Runtime)
    rt.store = _FakeStore()
    return rt


def _executing_task(tid: str):
    from myagent.task import State, Task
    t = Task(tid)
    for nxt in (State.INTERPRETING, State.PLANNING, State.POLICY_CHECK,
                State.EXECUTING):
        t.to(nxt)
    return t


def test_pause_gate_waits_then_resume_passes():
    from myagent.task import State
    rt, t = _runtime_stub(), _executing_task("p1")
    assert rt._pause_gate(t) is True            # not paused: no wait
    t.to(State.PAUSED)
    threading.Timer(0.25, lambda: t.to(State.EXECUTING)).start()
    started = time.time()
    assert rt._pause_gate(t) is True
    assert time.time() - started >= 0.2         # it really waited
    assert "paused" in rt.store.traces and "resumed" in rt.store.traces


def test_pause_gate_cancel_while_paused_stops():
    from myagent.task import State
    rt, t = _runtime_stub(), _executing_task("p2")
    t.to(State.PAUSED)
    threading.Timer(0.25, lambda: t.to(State.CANCELLED)).start()
    assert rt._pause_gate(t) is False


def test_pause_resume_ops_registered_and_persist():
    rs = _read("runtime/myagent/runtime.py")
    assert '@bridge.op("PauseTask")' in rs
    assert '@bridge.op("ResumeTask")' in rs
    assert "def _persist_task_state" in rs
    assert rs.count("_pause_gate(task)") >= 3   # _execute ×2 + confirm paths


# ── contract: 43 ops ───────────────────────────────────────────────────────

def test_ipc_contract_has_pause_resume_43_ops():
    schema = json.loads(_read("contracts/ipc.schema.json"))
    ops = schema["properties"]["op"]["enum"]
    assert "PauseTask" in ops and "ResumeTask" in ops
    assert len(ops) == 43
    assert 'PauseTask' in _read("apps/desktop/src/lib/ipc.ts")


# ── speaker gate serialization (source pins; hook behavior is vitest-side) ─

def test_gate_serialized_and_verify_capped():
    ts = _read("apps/desktop/src/features/voice/use-live-voice.ts")
    assert "gateChain" in ts and "gateGeneration" in ts
    assert "GATE_VERIFY_MAX_SAMPLES = 160000" in ts
    assert "gateGeneration += 1" in ts           # discard invalidates queued
    assert "verify(pcmBase64(verifyPart))" in ts


# ── voiceprint model integrity ─────────────────────────────────────────────

def test_model_sha256_pin_and_hash_helper(tmp_path):
    from myagent.voiceprint.embedder import MODEL_SHA256, _file_sha256
    assert MODEL_SHA256 == (
        "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b")
    f = tmp_path / "m.onnx"
    f.write_bytes(b"abc")
    assert _file_sha256(f) == hashlib.sha256(b"abc").hexdigest()


def test_model_ready_requires_exact_size(tmp_path, monkeypatch):
    from myagent.voiceprint.embedder import (
        MODEL_FILENAME, MODEL_SIZE, model_ready)
    monkeypatch.delenv("AURA_VOICE_MODEL", raising=False)
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    dest = tmp_path / "models" / MODEL_FILENAME
    dest.parent.mkdir(parents=True)
    with open(dest, "wb") as fh:
        fh.truncate(MODEL_SIZE - 1)              # one byte short: NOT ready
    assert model_ready() is False
    with open(dest, "wb") as fh:
        fh.truncate(MODEL_SIZE)
    assert model_ready() is True


# ── MCP list_changed + OAuth honesty ───────────────────────────────────────

def test_http_sse_surfaces_list_changed():
    from myagent.mcp.client import HttpTransport
    from myagent.mcp.models import ServerConfig
    cfg = ServerConfig.from_dict(
        {"name": "x", "category": "web_search", "transport": "http",
         "url": "http://127.0.0.1:9"})
    tr = HttpTransport(cfg, {})
    seen: list[str] = []
    tr.on_notification = lambda m, p: seen.append(m)
    text = ('data: {"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n\n'
            'data: {"jsonrpc":"2.0","id":7,"result":{}}\n')
    out = tr._from_sse(text, 7)
    assert seen == ["notifications/tools/list_changed"]
    assert out.get("id") == 7


class _FakeClient:
    def __init__(self, tools):
        self._tools = tools

    def list_tools(self):
        return list(self._tools)

    def list_resources(self):
        return []

    def list_prompts(self):
        return []

    def close(self):
        return None


def _tool(name: str) -> dict:
    return {"name": name, "description": name,
            "inputSchema": {"type": "object", "properties": {}}}


def test_manager_refreshes_tools_on_list_changed(tmp_path):
    from myagent.mcp.manager import McpManager
    mgr = McpManager(home=tmp_path)
    pub = mgr.add_server(
        {"name": "FakeSV", "category": "web_search", "transport": "http",
         "url": "http://127.0.0.1:9"}, connect=False)
    sid = pub["id"]
    cfg = mgr._servers[sid]
    emitted: list[tuple[bool, list[str]]] = []
    mgr._bridge = lambda c, tools, added: emitted.append(
        (added, [t.verb for t in tools]))
    conn = mgr._discover(cfg, _FakeClient([_tool("alpha")]))
    mgr._conns[sid] = conn
    assert any("alpha" in v for v in conn.verb_of.values())

    conn.client._tools = [_tool("beta")]
    mgr._on_notification(sid, "notifications/tools/list_changed")
    deadline = time.time() + 5
    while time.time() < deadline and not any(
            "beta" in v for v in conn.verb_of.values()):
        time.sleep(0.05)
    verbs = list(conn.verb_of.values())
    assert verbs and all("beta" in v for v in verbs)
    assert (True, verbs) in emitted and any(not a for a, _ in emitted)


def test_mcp_401_guidance_names_oauth_limit():
    src = _read("runtime/myagent/mcp/client.py")
    assert "browser" in src and "$secret:MY_TOKEN" in src


# ── planner named-tool rule ────────────────────────────────────────────────

def test_planner_prompt_named_tool_wins():
    src = _read("runtime/myagent/providers/router.py")
    assert "you MUST use that named tool" in src
    assert "mcp__<server>__<tool>" in src


# ── UI wiring pins ─────────────────────────────────────────────────────────

def test_pause_resume_wired_end_to_end():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    assert "action === 'pause' || action === 'resume'" in shim
    assert "'E_NOT_WIRED'" not in shim.split("action === 'pause'")[1][:600]
    backend = _read("apps/desktop/src/bridge/backend.ts")
    assert "'PauseTask'" in backend and "'ResumeTask'" in backend
    dash = _read("apps/desktop/src/gen1/components/dashboard.tsx")
    assert 't.status === "EXECUTING"' in dash
    assert 't.status === "PAUSED"' in dash
    assert '"RUNNING"' not in dash and ">Redo uncertain<" not in dash


def test_visible_error_states():
    store = _read("apps/desktop/src/gen1/lib/store.ts")
    assert "tasksError" in store and "settingsError" in store
    assert "visualError" in store
    assert _read("apps/desktop/src/gen1/pages/pages.tsx").count("logErr") >= 3
    settings = _read("apps/desktop/src/gen1/pages/settings.tsx")
    assert "settingsError" in settings and "recordPhrasePcmB64(ms = 4000, deviceId" in settings
    assert "micId" in settings
    backend = _read("apps/desktop/src/bridge/backend.ts")
    assert "available: true, input, output" in backend   # devices stub is real now
