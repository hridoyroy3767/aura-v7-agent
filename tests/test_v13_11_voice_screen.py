"""v13.11 — the two field fixes from runtime-4.log (user report 2026-12-24).

1. VOICE can now see and act on the screen. The three R2 screen verbs
   (explain_screenshot / screen_click / screen_type) ride the audio path as
   approval-mediated REQUESTS: `handle_tool_invoke` parks them on the same
   Allow/Deny card as typed chat and returns immediately; `ConfirmResult`
   runs exactly the shown payload through the normal confirm machinery. R3+
   stays refused (test_v71 pins that), and the voice tool list declares only
   R0/R1 + these three.
2. Local routing: "স্ক্রিন দেখো" reaches explain_screenshot, and the screen
   word never rides into a click/type target ("স্ক্রিনে ওই বাটনে চাপ দাও"
   searches for "ওই বাটনে", not "স্ক্রিনে ওই বাটনে").
"""
from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from myagent.errors import AuraError, Code
from myagent.orchestration.local_intents import local_plan
from myagent.policy.policy import PolicyEngine
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault

ROOT = pathlib.Path(__file__).resolve().parent.parent


# ── voice R2 → approval card round-trip ──────────────────────────────────────

def _runtime(tmp_path):
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    from myagent.tools.executor import Executor
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    rt = Runtime(router=None, store=store, engine=eng, executor=ex)
    return rt


def test_voice_screen_click_parks_on_the_approval_card(tmp_path):
    rt = _runtime(tmp_path)
    out = asyncio.run(rt.handle_tool_invoke(
        {"verb": "screen_click", "args": {"target": "ওই বাটনে"}}))
    assert out["ok"] is True and out["pending_approval"] is True
    ap = out["approvals"][0]
    assert ap["verb"] == "screen_click" and ap["args"]["target"] == "ওই বাটনে"
    # the approval is real: in pending, in the store, bound to this payload
    assert ap["approval_id"] in rt.pending
    row = rt.store.conn.execute(
        "SELECT decision FROM approvals WHERE id=?", (ap["approval_id"],)).fetchone()
    assert row is not None and row["decision"] is None
    task = rt.tasks[out["task_id"]]
    assert task.state.value == "awaiting_approval"


def test_voice_explain_screenshot_runs_immediately_no_approval(tmp_path):
    """v13.14 (user directive): explaining the screen is R1 — the voice
    request executes at once, no Allow/Deny card."""
    rt = _runtime(tmp_path)
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)

    class FakeScreen:
        def take_screenshot(self):
            return {"path": str(shot), "width": 4, "height": 4,
                    "bytes": len(shot.read_bytes())}

    class FakeRouter:
        def describe_image(self, data, prompt):
            return "A calm desktop."

    rt.executor.screen = FakeScreen()
    rt.executor.router = FakeRouter()
    out = asyncio.run(rt.handle_tool_invoke({"verb": "explain_screenshot", "args": {}}))
    assert out.get("pending_approval") is not True
    assert out["ok"] is True
    assert "result" in out
    assert out["result"]["ok"] is True
    assert out["result"]["verified"] is True
    assert "calm desktop" in out["result"]["data"]["description"]


def test_voice_r2_never_executes_without_the_human(tmp_path):
    """The park must not have run the verb: no evidence, no side effect."""
    rt = _runtime(tmp_path)
    out = asyncio.run(rt.handle_tool_invoke({"verb": "screen_type", "args": {"text": "hello"}}))
    assert out["pending_approval"] is True
    assert "result" not in out and "evidence" not in out
    aid = out["approvals"][0]["approval_id"]
    rt.handle_confirm(aid, "deny")
    # after the deny the pending entry is gone — a late second confirm refuses
    with pytest.raises(AuraError) as e:
        rt.handle_confirm(aid, "approve")
    assert e.value.code is Code.E_APPROVAL_MISMATCH


# ── local routing: the screen word never pollutes the target ─────────────────

def test_bangla_screen_view_phrasings_reach_explain():
    for text in ("স্ক্রিন দেখো", "স্ক্রিনটা দেখাও", "স্ক্রিন দেখাও"):
        plan = local_plan(text)
        assert plan is not None and plan.steps[0].verb == "explain_screenshot", text


def test_screenshot_file_phrasings_still_do_not_explain():
    # "স্ক্রিনশট দেখাও" = show the screenshot FILE — a different request
    # (pinned since v13.5); the recorder keeps "স্ক্রিন রেকর্ড কর".
    for text in ("স্ক্রিনশট দেখাও", "স্ক্রিন রেকর্ড কর"):
        plan = local_plan(text)
        assert plan is None or plan.steps[0].verb != "explain_screenshot", text


def test_screen_word_never_rides_into_a_click_target():
    plan = local_plan("স্ক্রিনে ওই বাটনে চাপ দাও")
    assert plan is not None and plan.steps[0].verb == "screen_click"
    target = plan.steps[0].args["target"]
    assert "স্ক্রিন" not in target
    assert "বাটনে" in target


def test_screen_word_never_rides_into_typed_text():
    plan = local_plan("স্ক্রিনে হ্যালো বন্ধু টাইপ করো")
    assert plan is not None and plan.steps[0].verb == "screen_type"
    text = plan.steps[0].args["text"]
    assert "স্ক্রিন" not in text
    assert text == "হ্যালো বন্ধু"


def test_screenshot_as_click_target_is_kept():
    # a screenshot IS a thing you can click — only screen words are stripped
    plan = local_plan("স্ক্রিনশটে ক্লিক করো")
    assert plan is not None and plan.steps[0].verb == "screen_click"
    assert "স্ক্রিনশট" in plan.steps[0].args["target"]


# ── the voice tool list declares the screen verbs (both copies) ──────────────

def test_voice_tool_list_declares_exactly_the_three_screen_verbs():
    rust = json.loads((ROOT / "contracts" / "voice_tools.json").read_text(encoding="utf-8"))
    ts = json.loads((ROOT / "apps" / "desktop" / "src" / "lib" /
                     "voice-tools.json").read_text(encoding="utf-8"))
    assert rust == ts
    names = {t["name"] for t in rust}
    assert {"explain_screenshot", "screen_click", "screen_type"} <= names
    click = next(t for t in rust if t["name"] == "screen_click")
    assert click["parameters"]["required"] == ["target"]
    typing = next(t for t in rust if t["name"] == "screen_type")
    assert typing["parameters"]["required"] == ["text"]
