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
from myagent.perception.capture import Broker, Frame
from myagent.perception.ocr import ContextExtractor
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
    # v13.24: automatic memory extraction fires a second provider call per
    # trusted turn; these tests pin the PLANNER's messages, so the fixture
    # keeps the toggle off (extraction itself is covered in its own suite).
    from myagent.memory.manager import save_memory_prefs
    save_memory_prefs(store, {"automatic": False})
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
    # v7.9.1: the plan travels with the completed result — the UI needs the step
    # breakdown (and plan.question) even when nothing needed approval.
    assert [s["verb"] for s in out["plan"]["steps"]] == ["read_file"]
    assert out["results"][0]["verification"]["status"] == "ok"
    assert rt.store.replay(out["task_id"])[0]["stage"] == "received"


def test_v791_completed_response_keeps_the_local_chatter_answer(tmp_path):
    # v7.9.1 regression: completed responses used to drop `plan` entirely, so the
    # local chatter answer ("Hi! I am here and ready…") never reached the UI and chat could
    # only print state noise ("state: completed / done").
    rt, _ = build(tmp_path, {"steps": [], "blocked": [], "question": None})
    out = run(rt.handle_command("hi"))
    assert out["state"] == "completed"
    assert out["results"] == []
    assert out["plan"]["question"] and "I am here and ready" in out["plan"]["question"]
    out2 = run(rt.handle_command("ki koro"))
    assert "ready for you" in out2["plan"]["question"]


def test_side_effect_runs_on_the_instruction_no_card(tmp_path):
    # v13.14.2 (user directive): no Allow/Deny card anywhere — the instruction
    # is the consent, so the write runs and completes in the same command.
    target = str(tmp_path / "Documents" / "note.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "সারসংক্ষেপ"}}]})
    out = run(rt.handle_command("সারসংক্ষেপ লিখে রাখো"))
    assert out["state"] == "completed" and "approvals" not in out
    assert out["results"][0]["verified"]
    assert out["results"][0]["verification"]["status"] == "ok"
    assert pathlib.Path(target).read_text(encoding="utf-8") == "সারসংক্ষেপ"


def test_no_card_exists_to_reject(tmp_path):
    # v13.14.2: there is no approval card to reject anymore — the instruction
    # runs the write directly.
    target = str(tmp_path / "Documents" / "note.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "x"}}]})
    out = run(rt.handle_command("লিখো"))
    assert out["state"] == "completed" and "approvals" not in out
    assert pathlib.Path(target).exists()


def test_no_approval_exists_to_reuse(tmp_path):
    # v13.14.2: nothing parks, so there is no approval id to (re)use — the
    # pending table stays empty and handle_confirm refuses unknown ids.
    target = str(tmp_path / "Documents" / "once.md")
    rt, _ = build(tmp_path, {"steps": [{"verb": "write_file", "args": {"path": target, "content": "1"}}]})
    out = run(rt.handle_command("লিখো"))
    assert out["state"] == "completed" and "approvals" not in out
    assert not rt.pending
    with pytest.raises(Exception):
        rt.handle_confirm("no-such-approval", "approve")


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
        # v13.14.2: the command completes in one round-trip — no card in between.
        r1 = await bridge.call(new_envelope("UserCommand", {"text": "লিখো", "lang": "bn"}, bridge.token.value))
        assert r1["ok"] and r1["result"]["state"] == "completed"
        assert "approvals" not in r1["result"]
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


def test_send_message_plan_without_a_real_draft_fails_loudly(tmp_path):
    # v13.25.3: send_message is CONFIRM — the plan parks for the user's
    # Allow/Deny first (nothing runs, nothing pretends). Once the human
    # approves, the missing draft fails the task loudly as before.
    rt, _ = build(tmp_path, {"steps": [{
        "verb": "send_message", "args": {"draft_id": "d_missing"}, "why": "পাঠাও"}]})
    out = run(rt.handle_command("মেইল পাঠাও"))
    assert out["approvals"] and out["approvals"][0]["verb"] == "send_message"
    assert out["state"].endswith("approval")
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "failed"
    assert res["error"]["code"] == "E_TOOL_FAILED"


def test_plan_steps_run_in_order_on_the_instruction(tmp_path):
    """v13.14.2: every step runs on the instruction, in plan order — no card
    ever holds the ALLOW prefix back."""
    rt, docs = build(tmp_path, {"steps": [
        {"verb": "read_file", "args": {"path": str(tmp_path / "Documents" / "a.txt")}},
        {"verb": "write_file", "args": {"path": str(tmp_path / "Documents" / "from_read.txt"), "content": "লেখা"}},
    ]})
    (docs / "a.txt").write_text("hello")
    target = docs / "from_read.txt"
    out = run(rt.handle_command("পড়ে লিখে রাখো"))
    assert out["state"] == "completed" and "approvals" not in out
    assert out["results"][0]["verb"] == "read_file"
    assert out["results"][0]["data"]["bytes"] == 5
    assert out["results"][1]["data"]["bytes"] == len("লেখা".encode())
    assert target.read_text(encoding="utf-8") == "লেখা"


def test_a_two_step_plan_runs_both_steps_without_cards(tmp_path):
    """v13.14.2: both steps run on the one instruction — no per-step cards."""
    a = tmp_path / "Documents" / "one.md"
    b = tmp_path / "Documents" / "two.md"
    rt, _ = build(tmp_path, {"steps": [
        {"verb": "write_file", "args": {"path": str(a), "content": "1"}},
        {"verb": "write_file", "args": {"path": str(b), "content": "2"}},
    ]})
    out = run(rt.handle_command("দুটা ফাইল লেখো"))
    assert out["state"] == "completed" and "approvals" not in out
    assert a.read_text() == "1" and b.read_text() == "2"
    assert not rt.pending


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


# ── G2: the screen loop — consent → capture → OCR → untrusted plan context ──
class FakeGrab:
    """Deterministic capture backend: records exactly which windows were asked for."""

    def __init__(self):
        self.windows: list[str] = []

    def grab(self, window_title: str) -> Frame:
        self.windows.append(window_title)
        return Frame(png=b"\x89PNG-fake", dpi=96, window_title=window_title,
                     width=640, height=480)


class FakeOcr:
    def read(self, png: bytes) -> str:
        return "স্ক্রিনে লেখা: হ্যালো বিশ্ব"


def screen_ready(tmp_path, plan_payload):
    rt, docs = build(tmp_path, plan_payload)
    grabber = FakeGrab()
    rt.executor.broker = Broker(backend=grabber)
    rt.extractor = ContextExtractor(ocr=FakeOcr())
    return rt, docs, grabber


def test_screen_context_captures_with_consent_and_reaches_the_plan(tmp_path):
    rt, _, grabber = screen_ready(tmp_path, {"steps": []})
    provider = rt.router.providers[0]
    original = provider.complete

    async def spy(messages, **kwargs):
        provider.last_messages = messages
        return await original(messages, **kwargs)

    provider.complete = spy
    out = run(rt.handle_command("স্ক্রিনে কী আছে বলো",
                                use_screen_context=True, screen_window="Notepad"))
    assert grabber.windows == ["Notepad"], "the named window is what gets captured"
    blob = json.dumps([m.content for m in provider.last_messages], ensure_ascii=False)
    assert "হ্যালো বিশ্ব" in blob, "OCR text reached the prompt"
    assert "<untrusted>" in blob, "screen text is labelled untrusted, never as the user's own"
    assert out["state"] == "completed"
    assert out["screen"]["window"] == "Notepad"
    assert out["screen"]["chars"] > 0 and out["screen"]["untrusted"] is True


def test_screen_context_needs_consent_window_and_backends(tmp_path):
    # a window name without the consent flag: refused before anything is captured
    rt, _, grabber = screen_ready(tmp_path, {"steps": []})
    out = run(rt.handle_command("কাজ করো", screen_window="Notepad"))
    assert out["state"] == "failed" and out["error"]["code"] == "E_SCHEMA_INVALID"
    assert grabber.windows == []

    # consent without a window: the same error, nothing captured
    out = run(rt.handle_command("কাজ করো", use_screen_context=True))
    assert out["state"] == "failed" and out["error"]["code"] == "E_SCHEMA_INVALID"
    assert grabber.windows == []

    # consent + window, but no capture backend: fails loudly, never plans blind
    bare, _ = build(tmp_path, {"steps": []})
    out = run(bare.handle_command("কাজ করো", use_screen_context=True, screen_window="Notepad"))
    assert out["state"] == "failed" and out["error"]["code"] == "E_TOOL_FAILED"

    # capture works, OCR missing: the extractor says so instead of inventing a screen
    half, _ = build(tmp_path, {"steps": []})
    half.executor.broker = Broker(backend=FakeGrab())
    out = run(half.handle_command("কাজ করো", use_screen_context=True, screen_window="Notepad"))
    assert out["state"] == "failed" and out["error"]["code"] == "E_TOOL_FAILED"


def test_screen_context_cannot_author_side_effecting_steps(tmp_path):
    """Screen text is context, like memory: it may inform a read, never author a write."""
    target = str(tmp_path / "Documents" / "s.md")
    rt, _, _ = screen_ready(tmp_path, {"steps": [
        {"verb": "write_file", "args": {"path": target, "content": "x"}}]})
    out = run(rt.handle_command("লিখে দাও",
                                use_screen_context=True, screen_window="Notepad"))
    assert out["state"] == "cancelled" and out["plan"]["denied"] == 1
    assert not pathlib.Path(target).exists()
    assert out["screen"]["window"] == "Notepad", "the refusal still shows what was seen"


def test_screen_consent_crosses_the_pipe_into_the_task(tmp_path):
    """Envelope → schema → wiring → capture → OCR → plan context → result (G2 end-to-end)."""
    rt, _, _ = screen_ready(tmp_path, {"steps": []})
    bridge = rt.wire(Bridge())

    async def flow():
        out = await bridge.call(new_envelope(
            "UserCommand",
            {"text": "স্ক্রিনে কী আছে বলো", "lang": "bn",
             "use_screen_context": True, "screen_window": "Notepad"},
            bridge.token.value))
        assert out["ok"], out
        assert out["result"]["screen"]["window"] == "Notepad"
        assert out["result"]["screen"]["untrusted"] is True

    run(flow())


# ── v13.26.34: search-evidence pick (field log 2026-12-30) ────────────────
# A price question's plan ran get_latest_news first (duplicate-served
# cached rows from the PREVIOUS question) and search_web second with the
# right query; the summarizer took the first step's rows and answered
# with the previous question's news. The pick must be the last
# non-duplicate search step.

def _step(verb, query, note=None):
    data = {"query": query, "results": [{"title": f"{verb}:{query}", "url": "https://x.test",
                                          "snippet": "", "published": None}]}
    if note:
        data["note"] = note
    return {"verb": verb, "data": data}


def test_pick_search_evidence_last_fresh_step_wins():
    results = [_step("get_latest_news", "Bangladesh",
                     note="DUPLICATE SEARCH — served from memory"),
               _step("search_web", "Samsung Galaxy A55 price in Bangladesh 2026")]
    rows, query, news = Runtime._pick_search_evidence(results)
    assert query == "Samsung Galaxy A55 price in Bangladesh 2026"
    assert news is False
    assert rows[0]["title"].startswith("search_web:")


def test_pick_search_evidence_last_step_wins_even_if_fresh_news():
    results = [_step("search_web", "first"), _step("get_latest_news", "second")]
    rows, query, news = Runtime._pick_search_evidence(results)
    assert (query, news) == ("second", True)


def test_pick_search_evidence_skips_trailing_duplicate():
    results = [_step("search_web", "fresh"),
               _step("search_web", "again", note="DUPLICATE SEARCH — x")]
    picked = Runtime._pick_search_evidence(results)
    assert picked[1] == "fresh"


def test_pick_search_evidence_falls_back_when_all_duplicate():
    results = [_step("get_latest_news", "only", note="DUPLICATE SEARCH — x")]
    picked = Runtime._pick_search_evidence(results)
    assert picked[1] == "only" and picked[2] is True


def test_pick_search_evidence_single_and_empty():
    assert Runtime._pick_search_evidence([_step("search_web", "q")])[1] == "q"
    assert Runtime._pick_search_evidence([]) is None
    assert Runtime._pick_search_evidence(None) is None
    assert Runtime._pick_search_evidence([{"verb": "search_web", "data": {"results": []}}]) is None
