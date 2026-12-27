"""v13.16.1 — the card is gone; its WORDS must be gone too (user field report).

The user reported the agent still SAYING "তুমি allow করো" (press Allow)
before clicks, then doing the thing itself. Root causes found and fixed:

1. `voice.rs` VOICE_SYSTEM_PROMPT literally instructed the voice model to
   tell the user to press Allow in a banner — a banner that no longer exists.
2. The planner preamble said screen descriptions happen "after the user's
   approval".
3. `handle_tool_invoke` only rescued R2 verbs from the untrusted-source
   refusal, so by voice an R3/R4 verb (trash, send_message, submit_form)
   was refused and the model improvised an apology/permissionExchange.
4. `local_intents` plan "why" strings said "(the gate still asks)" /
   "(R2 card follows)"; `formatReply` had a "press Allow or Deny" sentence;
   Settings still showed an "Ask before sensitive actions" toggle.

These tests pin the expulsion: banned phrases must not reappear in the
model-facing prompts or user-facing reply code, the preamble must state
there is no approval step, and the trusted re-decide chain must ALLOW an
R3/R4 verb (so the runtime rescue can execute it on the spoken instruction).

v13.25.3 supersedes the no-card stance for five high-impact verbs (user
directive "smart" scope): the preamble now describes the runtime's
Allow/Deny confirmation honestly, and the re-decide chain ends at CONFIRM
(park) instead of ALLOW. The banned-phrase pins below still stand.
"""
from __future__ import annotations

import pathlib

from myagent.policy.policy import Code, PolicyEngine, Verdict
from myagent.providers.router import SECURITY_PREAMBLE

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_planner_preamble_approval_wording_is_current():
    # v13.25.3: most actions run on the instruction; the five high-impact
    # verbs show an Allow/Deny confirmation from the RUNTIME (not a question
    # the model asks). The preamble must say exactly that — and must never
    # claim an action ran before its result returns.
    flat = " ".join(SECURITY_PREAMBLE.split())   # prose wraps lines; match on words
    assert "after the user's approval" not in flat
    assert "NO approval step anywhere" not in flat
    assert "never ask the user to allow" in flat
    assert "Allow/Deny confirmation" in flat


def test_voice_system_prompt_never_tells_user_to_press_allow():
    rs = _read("apps/desktop/src-tauri/src/voice.rs")
    assert "press Allow" not in rs
    assert "approval banner" not in rs.lower()
    assert "NO approval step" in rs


def test_no_user_facing_allow_language_left():
    assert "needs your approval" not in _read("apps/desktop/src/bridge/backend.ts")
    assert "Allow or Deny in the banner" not in _read("apps/desktop/src/bridge/backend.ts")
    li = _read("runtime/myagent/orchestration/local_intents.py")
    assert "gate still asks" not in li
    assert "card follows" not in li
    assert "confirmHighRisk" not in _read("apps/desktop/src/gen1/pages/settings.tsx")


def test_runtime_rescue_is_not_r2_only_anymore():
    src = _read("runtime/myagent/runtime.py")
    assert 'spec.get("riskClass") == "R2"' not in src


def test_r3_r4_verbs_redecide_trusted_to_confirm(tmp_path):
    """The chain the voice rescue relies on: untrusted refusal (R3/R4) →
    trusted re-decide → CONFIRM (parks for the human; v13.25.3 "smart"
    scope). run_shell (R5) refuses either way."""
    eng = PolicyEngine(allow_roots=(tmp_path,))
    for verb, args in (
        ("trash", {"path": str(tmp_path / "x.txt")}),
        ("send_message", {"draft_id": "d1"}),
        ("submit_form", {"form_id": "f1"}),
    ):
        untrusted = eng.decide(verb, args, untrusted_source=True)
        assert untrusted.verdict is Verdict.DENY, verb
        assert untrusted.code is Code.E_UNTRUSTED_INSTRUCTION, (verb, untrusted.code)
        trusted = eng.decide(verb, args, untrusted_source=False)
        assert trusted.verdict is Verdict.CONFIRM, (verb, trusted.verdict)
    refused = eng.decide("run_shell", {}, untrusted_source=False)
    assert refused.verdict is Verdict.DENY
