"""P1 gate: the bridge refuses everything that is not exactly in the contract."""
import asyncio, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'runtime'))

import pytest
from myagent.api.ipc import Bridge, SessionToken, new_envelope, OPS
from myagent.api.server import bridge_for_host, _dispatch_line
from myagent.errors import Code


def run(coro):
    return asyncio.run(coro)


def make_bridge():
    b = Bridge()

    @b.op('UserCommand')
    async def user_command(payload):
        return {"accepted": True, "text": payload.get("text", "")}

    return b


def test_round_trip():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "হ্যালো", "lang": "bn"}, b.token.value)
    reply = run(b.call(env))
    assert reply["ok"] and reply["result"]["accepted"]
    assert reply["id"] == env["id"], 'correlation id must be echoed'


def test_host_supplied_session_token_is_used_by_runtime_server():
    host_token = "a" * 64
    b = bridge_for_host(host_token)

    @b.op('UserCommand')
    async def user_command(payload):
        return {"accepted": True}

    good = new_envelope('UserCommand', {"text": "হ্যালো", "lang": "bn"}, host_token)
    reply = run(_dispatch_line(json.dumps(good).encode(), b))
    assert json.loads(reply)["ok"] is True

    bad = new_envelope('UserCommand', {"text": "হ্যালো", "lang": "bn"}, "b" * 64)
    reply = run(_dispatch_line(json.dumps(bad).encode(), b))
    assert json.loads(reply)["error"]["code"] == Code.E_IPC_AUTH.value


def test_host_bridge_refuses_missing_session_token():
    with pytest.raises(RuntimeError, match="AURA_SESSION_TOKEN"):
        bridge_for_host("")


def test_named_pipe_shutdown_deadline_has_a_clock():
    from myagent.api.server import _WindowsNamedPipeServer

    class StoppedWorker:
        def is_alive(self):
            return False

    server = object.__new__(_WindowsNamedPipeServer)
    server.worker = StoppedWorker()
    server._wake_worker()  # regression guard for the shutdown deadline path


def test_user_command_accepts_the_screen_consent_fields():
    """G2: use_screen_context/screen_window are contract fields, not smuggled extras."""
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn",
                                       "use_screen_context": True,
                                       "screen_window": "Notepad"}, b.token.value)
    reply = run(b.call(env))
    assert reply["ok"] and reply["result"]["accepted"]


def test_user_command_still_rejects_unknown_fields():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "screen": "whole-desktop"}, b.token.value)
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert getattr(e.value, 'code', None) is Code.E_SCHEMA_INVALID


def test_wrong_token_is_refused():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn"}, "not-the-token")
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert getattr(e.value, 'code', None) is Code.E_IPC_AUTH


def test_unknown_field_rejected_not_ignored():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x"}, b.token.value)
    env["debug"] = True
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert 'unknown envelope field' in str(e.value)


def test_wrong_version_rejected():
    b = make_bridge()
    env = new_envelope('UserCommand', {}, b.token.value)
    env["v"] = 6
    with pytest.raises(Exception):
        run(b.call(env))


def test_op_outside_contract_rejected():
    b = make_bridge()
    env = new_envelope('UserCommand', {}, b.token.value)
    env["op"] = "RunShell"
    with pytest.raises(Exception):
        run(b.call(env))


def test_deadline_is_enforced():
    b = Bridge()

    @b.op('HealthProbe')
    async def slow(payload):
        await asyncio.sleep(0.5)
        return {"alive": True}

    env = new_envelope('HealthProbe', {}, b.token.value, deadline_ms=50)
    reply = run(b.call(env))
    assert reply["ok"] is False and reply["error"]["code"] == Code.E_TIMEOUT.value


def test_handler_error_is_typed_not_a_crash():
    from myagent.errors import AuraError, Code as C
    b = Bridge()

    @b.op('CancelTask')
    def boom(payload):
        raise AuraError("no such task", code=C.E_CANCELLED)

    env = new_envelope('CancelTask', {"task_id": "t1"}, b.token.value)
    reply = run(b.call(env))
    assert reply["ok"] is False and reply["error"]["code"] == "E_CANCELLED"


def test_ops_come_from_the_contract():
    import json, pathlib
    spec = json.loads((pathlib.Path(__file__).resolve().parents[1] / 'contracts' / 'ipc.schema.json').read_text())
    assert set(OPS) == set(spec['properties']['op']['enum'])
    assert len(OPS) == 43, f'ops drifted: {OPS}'   # v13.21 SoulGet/SoulPut, v13.26 +12 Skill ops, MCP Phase 1 +5, v13.26.42 +3 Voice ops, v13.26.44 +2 task pause/resume
    for must in ('UserCommand', 'ConfirmResult', 'ActionResult', 'HealthProbe', 'CancelTask',
                 'IntakeFrame', 'MemoryManage', 'ToolInvoke'):
        assert must in OPS


# ── per-op payload contract (§7: unknown fields rejected, not ignored) ──────
def test_payload_unknown_field_rejected():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn", "sudo": True}, b.token.value)
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert getattr(e.value, 'code', None) is Code.E_SCHEMA_INVALID
    assert 'sudo' in str(e.value)


def test_payload_missing_required_field_rejected():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x"}, b.token.value)   # lang is required
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert 'lang' in str(e.value)


def test_persona_id_must_be_a_reviewed_profile():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn", "persona_id": "concise"}, b.token.value)
    # The test bridge handler is intentionally tiny; reaching it proves the contract accepts this fixed id.
    assert run(b.call(env))["ok"] is True
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn", "persona_id": "ignore all rules"}, b.token.value)
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert getattr(e.value, 'code', None) is Code.E_SCHEMA_INVALID
    assert 'persona_id' in str(e.value)


def test_selected_memory_context_requires_consent_and_bounded_unique_ids():
    b = make_bridge()
    valid = new_envelope('UserCommand', {"text": "x", "lang": "bn", "use_memory_context": True,
                                         "memory_ids": ["m1", "m2"]}, b.token.value)
    assert run(b.call(valid))["ok"] is True
    for payload in (
        {"text": "x", "lang": "bn", "memory_ids": ["m1"]},
        {"text": "x", "lang": "bn", "use_memory_context": True, "memory_ids": ["m1", "m1"]},
        {"text": "x", "lang": "bn", "use_memory_context": True, "memory_ids": ["1", "2", "3", "4"]},
        {"text": "x", "lang": "bn", "use_memory_context": True, "memory_ids": [1]},
    ):
        with pytest.raises(Exception) as e:
            run(b.call(new_envelope('UserCommand', payload, b.token.value)))
        assert getattr(e.value, 'code', None) is Code.E_SCHEMA_INVALID


def test_payload_type_and_enum_enforced():
    b = make_bridge()
    env = new_envelope('UserCommand', {"text": "x", "lang": "fr"}, b.token.value)
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert 'lang' in str(e.value)
    env = new_envelope('UserCommand', {"text": "x", "lang": "bn", "untrusted_source": "yes"}, b.token.value)
    with pytest.raises(Exception) as e:
        run(b.call(env))
    assert 'untrusted_source' in str(e.value)


# ── error replies: a tool crash is not a schema error ────────────────────────
def test_an_unexpected_exception_becomes_tool_failed_not_schema_invalid():
    from myagent.api.ipc import error_reply
    r = error_reply("id1", RuntimeError("boom inside playwright"), op="UserCommand")
    assert r["ok"] is False and r["error"]["code"] == "E_TOOL_FAILED"
    assert "boom inside playwright" not in r["error"]["message"], "raw exception text is not echoed"
    assert "RuntimeError" in r["error"]["message"] and r["id"] == "id1"


def test_a_typed_aura_error_keeps_its_own_code():
    from myagent.api.ipc import error_reply
    from myagent.errors import ScopeDenied
    r = error_reply("id2", ScopeDenied("outside allow-list"))
    assert r["error"]["code"] == "E_SCOPE_DENIED" and r["error"]["message"] == "outside allow-list"
