"""v13.9 — the user's screenshot (2026-12-24): two real field bugs, both pinned here.

1. "write about Open Ai" / "write about bangladesh" each produced an approval card
   to TYPE ON THE SCREEN instead of writing the requested text (_type_intent
   accepted "write" as an English lead word).
2. The reply said "review the Allow / Deny banner at the top of the window" and
   no banner was visible: a voice-agent state change cleared the pending confirm
   (fixed in the gen1 store; see the TS tests for the full life cycle).
3. The planner prompt never said how to answer a content request at all.
"""
from myagent.orchestration.local_intents import local_plan
from myagent.providers.router import SECURITY_PREAMBLE


def test_write_about_x_is_never_a_screen_typing_action():
    for text in ("write about Open Ai", "write about bangladesh",
                 "write an essay about liberty", "write a poem about the sea",
                 "Write About History"):
        assert local_plan(text) is None, f"{text!r} must go to the model, not screen_type"


def test_explicit_type_commands_still_work():
    plan = local_plan("type hello world")
    assert plan.steps[0].verb == "screen_type" and plan.steps[0].args["text"] == "hello world"
    plan = local_plan("টাইপ করো আমার নাম")
    assert plan.steps[0].verb == "screen_type" and plan.steps[0].args["text"] == "আমার নাম"


def test_type_alone_and_mid_sentence_type_still_go_to_the_model():
    assert local_plan("type") is None
    assert local_plan("what type of music is this") is None
    assert local_plan("type of file is this") is None


def test_planner_prompt_teaches_content_answers_and_the_exact_json_shape():
    p = SECURITY_PREAMBLE
    assert "CONTENT REQUESTS" in p
    assert '"question"' in p and '"steps": []' in p
    assert "write_file, screen_type" in p          # never an action just to answer
    assert '{"steps": [{"verb":' in p              # the exact shape is spelled out


# ── the user's exact words, end-to-end through the REAL runtime ─────────────
import asyncio
import json
import pathlib

from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Executor

import pytest


def _build(tmp_path, plan_payload):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps(plan_payload), "model": "recorded"}), encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                   executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))


def test_user_says_write_about_open_ai_and_gets_the_essay_not_an_approval(tmp_path):
    essay = "OpenAI is an AI research and deployment company known for ChatGPT."
    rt = _build(tmp_path, {"steps": [], "question": essay})
    out = asyncio.run(rt.handle_command("write about Open Ai"))
    assert out["state"] == "completed"
    assert out["plan"]["question"] == essay           # the answer itself, for the chat
    assert out["plan"]["steps"] == []                 # no screen_type, no write_file…
    assert out["plan"]["needs_approval"] == 0         # …so NO Allow/Deny card anywhere
    assert not any(r.get("approval_id") for r in out.get("results", []))


def test_user_says_write_about_bangladesh_and_gets_the_essay(tmp_path):
    essay = "Bangladesh is a country in South Asia, independent since 1971."
    rt = _build(tmp_path, {"steps": [], "question": essay})
    out = asyncio.run(rt.handle_command("write about bangladesh"))
    assert out["state"] == "completed" and out["plan"]["question"] == essay
    assert out["plan"]["needs_approval"] == 0


def test_a_real_typing_command_executes_on_the_instruction(tmp_path):
    # v13.14.2: the capability is intact — "type …" still routes to screen_type —
    # but it executes on the instruction now; no approval card gates it.
    plan = local_plan("type hello world")
    assert plan is not None and plan.steps[0].verb == "screen_type"
    assert plan.steps[0].args["text"] == "hello world"
    rt = _build(tmp_path, {"steps": []})
    out = asyncio.run(rt.handle_command("type hello world"))
    assert not out.get("approvals"), "no card may gate an explicit type command"
    assert out.get("state") != "awaiting_approval"


# ── the phrases our own hints teach users to say must actually work ────────
def test_run_diagnostics_works_offline_exactly_as_the_error_hints_promise():
    # ipc.ts tells the user: 'say "run diagnostics" and AURA will find the
    # problem itself' — and shows that hint when the MODEL is unavailable, so
    # this phrase must be a LOCAL intent, never a model round-trip.
    for text in ("run diagnostics", "run a diagnostic", "diagnostics",
                 "ডায়াগনস্টিক চালাও", "ডায়াগনস্টিক"):
        plan = local_plan(text)
        assert plan is not None and plan.steps[0].verb == "system_doctor", text


def test_diagnostics_phrases_still_respect_negation():
    assert local_plan("ডায়াগনস্টিক চালিও না") is None
    assert local_plan("do not run diagnostics") is None
