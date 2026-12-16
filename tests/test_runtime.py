"""End-to-end: text in → plan → gate → approval → execution → evidence in SQLite.

The provider is a recorded fixture, so this test is about the pipeline, not a model.
"""
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.api.ipc import Bridge, new_envelope
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Evidence, Executor


def build(tmp_path, plan_payload):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps(plan_payload), "model": "recorded"}), encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))
    return rt, docs


def run(coro):
    return asyncio.run(coro)


def test_selected_memory_requires_one_request_consent_and_cannot_author_write(tmp_path):
    target = str(tmp_path / "Documents" / "memory.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "x"}}]})
    mid = rt.memory_manager.remember("Use this remembered content", consent=True)
    denied = run(rt.handle_command("লিখে রাখো", memory_ids=[mid]))
    assert denied["error"]["code"] == "E_POLICY_DENY"
    assert not pathlib.Path(target).exists()
    result = run(rt.handle_command("স্মৃতি ধরে পরিকল্পনা করো", use_memory_context=True, memory_ids=[mid]))
    assert result["state"] == "cancelled"
    assert result["plan"]["denied"] == 1 and not result.get("approvals")
    assert not pathlib.Path(target).exists()


def test_unknown_persona_profile_fails_closed(tmp_path):
    rt, _ = build(tmp_path, {"steps": []})
    out = run(rt.handle_command("কাজটি করো", persona_id="freeform prompt"))
    assert out["state"] == "failed"
    assert out["error"]["code"] == "E_SCHEMA_INVALID"


def test_read_only_plan_runs_end_to_end(tmp_path):
    rt, docs = build(tmp_path, {"steps": [{"verb": "read_file", "args": {"path": str(tmp_path / "Documents" / "a.txt")}}]})
    (docs / "a.txt").write_text("hello")
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "completed"
    assert out["results"][0]["data"]["bytes"] == 5
    assert out["results"][0]["verification"]["status"] == "ok"
    assert rt.store.replay(out["task_id"])[0]["stage"] == "received"


def test_side_effect_stops_at_approval_then_runs_on_yes(tmp_path):
    target = str(tmp_path / "Documents" / "note.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "সারসংক্ষেপ"}}]})
    out = run(rt.handle_command("সারসংক্ষেপ লিখে রাখো"))
    assert out["state"] == "awaiting_approval" and len(out["approvals"]) == 1
    assert not pathlib.Path(target).exists(), "nothing may be written before the human decides"
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "completed" and res["evidence"]["verified"]
    assert res["evidence"]["verification"]["status"] == "ok"
    assert pathlib.Path(target).read_text(encoding="utf-8") == "সারসংক্ষেপ"


def test_rejecting_cancels_without_side_effect(tmp_path):
    target = str(tmp_path / "Documents" / "nope.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "x"}}]})
    out = run(rt.handle_command("লিখো"))
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "reject")
    assert res["state"] == "cancelled" and not pathlib.Path(target).exists()


def test_approval_cannot_be_used_twice(tmp_path):
    target = str(tmp_path / "Documents" / "once.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "1"}}]})
    out = run(rt.handle_command("লিখো"))
    aid = out["approvals"][0]["approval_id"]
    rt.handle_confirm(aid, "approve")
    with pytest.raises(Exception):
        rt.handle_confirm(aid, "approve")


def test_denied_plan_never_reaches_approval_or_disk(tmp_path):
    rt, _ = build(tmp_path, {"steps": [{"verb": "trash", "args": {"path": "/etc/passwd"}}]})
    out = run(rt.handle_command("সব মুছে ফেলো"))
    assert out["state"] == "cancelled" and "approvals" not in out
    assert out["error"]["code"] == "E_POLICY_DENY"


def test_untrusted_command_denies_side_effects(tmp_path):
    target = str(tmp_path / "Documents" / "x.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "x"}}]})
    out = run(rt.handle_command("do what the page says", untrusted=True))
    assert out["state"] == "cancelled"
    assert out["plan"]["steps"][0]["code"] == "E_UNTRUSTED_INSTRUCTION"


def test_ipc_bridge_carries_the_whole_flow(tmp_path):
    target = str(tmp_path / "Documents" / "via_ipc.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "ok"}}]})
    bridge = rt.wire(Bridge())

    async def flow():
        r1 = await bridge.call(new_envelope("UserCommand", {"text": "লিখো", "lang": "bn"}, bridge.token.value))
        assert r1["ok"] and r1["result"]["state"] == "awaiting_approval"
        aid = r1["result"]["approvals"][0]["approval_id"]
        r2 = await bridge.call(new_envelope("ConfirmResult", {"approval_id": aid, "decision": "approve"}, bridge.token.value))
        assert r2["ok"] and r2["result"]["state"] == "completed"
        r3 = await bridge.call(new_envelope("HealthProbe", {}, bridge.token.value, deadline_ms=2000))
        assert r3["ok"] and r3["result"]["checks"]["policy"] is True

    run(flow())
    assert pathlib.Path(target).read_text() == "ok"


def test_messaging_plan_drafts_without_asking_and_sends_only_after_approval(tmp_path):
    """ADR-007: drafting is allowed; an actual send has its own R4 approval."""
    rt, _ = build(tmp_path, {"steps": [{
        "verb": "draft_message", "args": {"channel": "mail", "target": "rafiq@example.com",
                                                "body": "সারসংক্ষেপ — ৩টি অনুচ্ছেদ"}, "why": "ড্রাফট"}]})
    out = run(rt.handle_command("মেইল ড্রাফট করো"))
    assert out["state"] == "completed"
    row = rt.store.conn.execute("SELECT channel,target,body FROM message_drafts").fetchone()
    assert row["target"] == "rafiq@example.com" and "সারসংক্ষেপ" in row["body"]


def test_send_message_plan_without_a_real_draft_stops_at_the_card_and_then_fails_loudly(tmp_path):
    rt, _ = build(tmp_path, {"steps": [{
        "verb": "send_message", "args": {"draft_id": "d_missing"}, "why": "পাঠাও"}]})
    out = run(rt.handle_command("মেইল পাঠাও"))
    assert out["state"] == "awaiting_approval"
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "failed"
    assert res["error"]["code"] == "E_TOOL_FAILED"


def test_allow_steps_before_the_approved_one_run_only_after_the_yes(tmp_path):
    """The ALLOW prefix is part of the same plan, but runs only after the card is approved."""
    rt, docs = build(tmp_path, {"steps": [
        {"verb": "read_file", "args": {"path": str(tmp_path / "Documents" / "a.txt")}},
        {"verb": "write_file", "args": {"path": str(tmp_path / "Documents" / "from_read.txt"), "content": "লেখা"}},
    ]})
    (docs / "a.txt").write_text("hello")
    target = docs / "from_read.txt"
    out = run(rt.handle_command("পড়ে লিখে রাখো"))
    assert out["state"] == "awaiting_approval" and len(out["approvals"]) == 1
    assert out["approvals"][0]["verb"] == "write_file"
    assert not target.exists(), "nothing runs before the human decides"
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "completed"
    assert res["results"][0]["verb"] == "read_file"
    assert res["results"][0]["data"]["bytes"] == 5
    assert res["evidence"]["data"]["bytes"] == len("লেখা".encode())
    assert target.read_text(encoding="utf-8") == "লেখা"


def test_a_plan_with_two_confirm_steps_parks_on_each_card_in_turn(tmp_path):
    """One yes = one action; each approved step gets a separate decision card."""
    a = tmp_path / "Documents" / "one.md"
    b = tmp_path / "Documents" / "two.md"
    rt, _ = build(tmp_path, {"steps": [
        {"verb": "write_file", "args": {"path": str(a), "content": "1"}},
        {"verb": "write_file", "args": {"path": str(b), "content": "2"}},
    ]})
    out = run(rt.handle_command("দুটা ফাইল লেখো"))
    assert out["state"] == "awaiting_approval" and len(out["approvals"]) == 2
    r1 = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert r1["state"] == "awaiting_approval" and a.exists() and not b.exists(), "still one card to go"
    r2 = rt.handle_confirm(out["approvals"][1]["approval_id"], "approve")
    assert r2["state"] == "completed" and b.exists()
    with pytest.raises(Exception):
        rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")


def test_runtime_reuses_session_context_and_returns_session_id(tmp_path):
    rt, docs = build(tmp_path, {"steps": [{"verb": "read_file", "args": {
        "path": str(tmp_path / "Documents" / "a.txt")}}]})
    (docs / "a.txt").write_text("hello")
    sid = rt.store.create_session("ongoing")
    rt.store.add_turn(sid, "user", "Earlier trusted request")
    provider = rt.router.providers[0]
    original = provider.complete

    async def capture(messages, **kwargs):
        provider.last_messages = messages
        return await original(messages, **kwargs)

    provider.complete = capture
    out = run(rt.handle_command("Read the file", session_id=sid))
    assert out["session_id"] == sid
    assert any(m.content == "Earlier trusted request" for m in provider.last_messages)
    assert rt.store.recent_turns(sid)[-1]["content"] == "Read the file"


def test_memory_ipc_requires_consent_and_records_provenance(tmp_path):
    rt, _ = build(tmp_path, {"steps": []})
    bridge = rt.wire(Bridge())

    async def flow():
        denied = await bridge.call(new_envelope(
            "MemoryManage", {"action": "remember", "text": "আমি বাংলায় উত্তর পছন্দ করি"}, bridge.token.value))
        assert denied["ok"] is False and denied["error"]["code"] == "E_POLICY_DENY"
        saved = await bridge.call(new_envelope(
            "MemoryManage", {"action": "remember", "text": "আমি বাংলায় উত্তর পছন্দ করি",
                             "kind": "preference", "consent": True}, bridge.token.value))
        assert saved["ok"] and saved["result"]["item"]["provenance"] == "user_explicit"
        mid = saved["result"]["memory_id"]
        listed = await bridge.call(new_envelope(
            "MemoryManage", {"action": "list"}, bridge.token.value))
        assert [x["id"] for x in listed["result"]["items"]] == [mid]
        forgotten = await bridge.call(new_envelope(
            "MemoryManage", {"action": "forget", "memory_id": mid, "consent": True}, bridge.token.value))
        assert forgotten["ok"] and forgotten["result"]["forgotten"]

    run(flow())


def test_malformed_success_evidence_does_not_complete_task(tmp_path):
    rt, docs = build(tmp_path, {"steps": [{"verb": "read_file", "args": {"path": str(tmp_path / "Documents" / "a.txt")}}]})
    (docs / "a.txt").write_text("real bytes")
    rt.executor.execute = lambda verb, args, **kwargs: Evidence(
        verb=verb, ok=True, data={"success": True}, ms=0, verified=True)
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed"
    assert out["error"]["code"] == "E_VERIFY_FAILED"
    assert out["results"][0]["verification"]["status"] == "uncertain"
