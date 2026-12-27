"""v13.0 — vision-based screen control, the real task list, and YouTube playback confirmation.

The user's gaps, each pinned here:
1. "see the screen and act on it" — screen_click / screen_type locate by vision and
   fail honestly when they cannot (no fake clicks, ever);
2. the Tasks page runs on the runtime's OWN task records (TaskList), never a
   hardcoded list;
3. YouTube playback is confirmed from AURA's own browser tabs when possible, and
   says plainly when it is not.
"""
from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from myagent.errors import AuraError, Code, ToolFailed
from myagent.orchestration.local_intents import local_plan
from myagent.orchestration.verifier import Verifier
from myagent.policy.policy import PolicyEngine
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.providers.router import FixtureProvider, Router
from myagent.tools.executor import Executor
from myagent.tools.vision_control import VisionControl, parse_locate_reply

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ── 1. locate-reply parsing: model JSON → real screen pixels ─────────────────

def test_locate_reply_converts_thousandths_to_real_pixels():
    raw = 'Sure! Here it is: {"found": true, "x": 500, "y": 250, "label": "Settings gear"} — done.'
    out = parse_locate_reply(raw, 1920, 1080)
    assert out["found"] is True
    assert out["x"] == 960 and out["y"] == 270
    assert out["label"] == "Settings gear"


def test_locate_reply_found_false_is_respected():
    out = parse_locate_reply('{"found": false, "x": 0, "y": 0, "label": ""}', 1920, 1080)
    assert out["found"] is False


def test_locate_reply_malformed_answers_fail_loudly_never_click():
    for bad in ["no json here", '{"found": true, "x": "left", "y": 5}',
                '{"found": true, "x": 5000, "y": 5}', '{"x": 500, "y": 500}']:
        with pytest.raises(ToolFailed):
            parse_locate_reply(bad, 1920, 1080)


# ── 2. the click / type flows with injected fakes ────────────────────────────

class FakeFrames:
    def __init__(self, w=100, h=80):
        self.w, self.h = w, h

    def grab(self):
        return bytes(self.w * self.h * 3), self.w, self.h


class FakePointer:
    def __init__(self):
        self.clicks = []
        self.typed = []

    def click_abs(self, x, y):
        self.clicks.append((x, y))
        return {"x": x, "y": y, "source": "fake"}

    def type_text(self, text):
        self.typed.append(text)
        return {"chars": len(text), "source": "fake"}


def make_control(vision_reply):
    pointer = FakePointer()
    control = VisionControl(frames=FakeFrames(), vision=lambda png, prompt: vision_reply,
                            pointer=pointer)
    return control, pointer


def test_click_target_finds_and_clicks_the_exact_pixels():
    control, pointer = make_control('{"found": true, "x": 500, "y": 500, "label": "OK button"}')
    out = control.click_target("the OK button")
    assert out["clicked"] is True and out["label"] == "OK button"
    assert pointer.clicks == [(50, 40)]           # center of a 100×80 screen


def test_click_target_not_found_fails_loudly_and_never_clicks():
    control, pointer = make_control('{"found": false, "x": 0, "y": 0, "label": ""}')
    with pytest.raises(ToolFailed) as exc:
        control.click_target("the purple elephant")
    assert "could not find" in str(exc.value)
    assert pointer.clicks == []                   # nothing was touched


def test_click_target_without_a_vision_provider_fails_honestly():
    control = VisionControl(frames=FakeFrames(), vision=None, pointer=FakePointer())
    with pytest.raises(ToolFailed) as exc:
        control.click_target("anything")
    assert "vision-capable AI provider" in str(exc.value)


def test_click_target_without_windows_fails_honestly():
    control = VisionControl(frames=None, vision=lambda png, p: "{}", pointer=None)
    with pytest.raises(ToolFailed) as exc:
        control.click_target("anything")
    assert "screen capture is not installed" in str(exc.value)


def test_type_text_types_and_optionally_clicks_first():
    control, pointer = make_control('{"found": true, "x": 1000, "y": 0, "label": "search box"}')
    out = control.type_text("hello world", target="the search box")
    assert out["typed"] is True and out["chars"] == 11 and out["clicked_first"] is True
    assert pointer.clicks == [(100, 0)] and pointer.typed == ["hello world"]
    control2, pointer2 = make_control('unused')
    out2 = control2.type_text("just text")
    assert out2["clicked_first"] is False and pointer2.clicks == []


def test_type_text_rejects_empty_and_oversized_text():
    control, _ = make_control("{}")
    with pytest.raises(AuraError):
        control.type_text("   ")
    with pytest.raises(AuraError):
        control.type_text("x" * 501)


# ── 3. contract + policy: both verbs exist, both are R2 (the gate asks) ──────

def test_contract_carries_the_vision_verbs_as_r2_with_typed_args():
    spec = json.loads((ROOT / "contracts" / "tools.schema.json").read_text(encoding="utf-8"))
    enum = spec["properties"]["verb"]["enum"]
    assert "screen_click" in enum and "screen_type" in enum
    for verb in ("screen_click", "screen_type"):
        entry = spec["x-verbs"][verb]
        # v13.14.2: the class still describes the action (R2), but the verdict is
        # ALLOW with no approval — the instruction is the consent.
        assert entry["riskClass"] == "R2" and entry["verdict"] == "ALLOW" and entry["requiresApproval"] is False
        assert entry["argsSchema"]["type"] == "object"
    assert spec["x-verbs"]["screen_click"]["argsSchema"]["required"] == ["target"]
    assert spec["x-verbs"]["screen_type"]["argsSchema"]["required"] == ["text"]


def test_the_permission_matrix_lists_the_new_verbs():
    matrix = (ROOT / "contracts" / "permission_matrix.md").read_text(encoding="utf-8")
    assert "`screen_click`" in matrix and "`screen_type`" in matrix


def test_executor_registers_both_verbs_and_fails_loud_without_backends():
    from myagent.tools.executor import TOOLS

    assert "screen_click" in TOOLS and "screen_type" in TOOLS
    ex = Executor(engine=PolicyEngine(allow_roots=(ROOT,)))
    args = {"target": "the OK button"}
    token = ex.engine.minter.mint("screen_click", args, "local-modify", ex.engine.session)
    with pytest.raises(ToolFailed) as exc:
        ex.execute("screen_click", args, approval=token)
    assert "vision-based screen control is not installed" in str(exc.value)


def test_policy_allows_both_verbs_on_the_instruction_but_not_for_untrusted_input():
    eng = PolicyEngine(allow_roots=(ROOT,))
    for verb, args in (("screen_click", {"target": "the gear"}),
                       ("screen_type", {"text": "hello"})):
        decision = eng.decide(verb, args)
        assert decision.verdict.value == "ALLOW"       # v13.14.2: no card — the ask runs it
        untrusted = eng.decide(verb, args, untrusted_source=True)
        assert untrusted.verdict.value == "DENY"       # untrusted input can never author it


# ── 4. local intents: Bangla + English, strict, negation-proof ──────────────

def test_local_intents_click_and_type_work_in_bangla_and_english():
    plan = local_plan("click on the Settings gear")
    assert plan.steps[0].verb == "screen_click"
    assert plan.steps[0].args["target"] == "settings gear"
    plan = local_plan("সেটিংস আইকনে ক্লিক করো")
    assert plan.steps[0].verb == "screen_click" and "সেটিংস" in plan.steps[0].args["target"]
    plan = local_plan("type hello world")
    assert plan.steps[0].verb == "screen_type" and plan.steps[0].args["text"] == "hello world"
    plan = local_plan("টাইপ করো আমার নাম")
    assert plan.steps[0].verb == "screen_type" and plan.steps[0].args["text"] == "আমার নাম"


def test_local_intents_click_type_false_positives_and_negation_never_fire():
    assert local_plan("ক্লিক করো না ইউটিউবে") is None      # negation disarms
    assert local_plan("click") is None                       # no target → the model asks
    assert local_plan("what type of music is this") is None  # "type" must lead
    assert local_plan("টাইপ") is None                        # native keyword alone


# ── 5. verifier: a vision click without its evidence is NOT success ─────────

def test_verifier_pins_the_vision_evidence_shapes():
    v = Verifier()

    def ev(verb, data):
        return {"ok": True, "verified": True, "verb": verb, "ms": 1, "data": data}

    good = v.verify(ev("screen_click", {"clicked": True, "target": "gear", "x": 1, "y": 2, "label": "Settings"}))
    assert good.ok
    bad = v.verify(ev("screen_click", {"clicked": True}))
    assert not bad.ok
    good2 = v.verify(ev("screen_type", {"typed": True, "chars": 5, "clicked_first": False}))
    assert good2.ok


# ── 6. TaskList: the runtime's own records, end to end ──────────────────────

def build_rt(tmp_path, plan_payload):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps(plan_payload), "model": "recorded"}), encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))
    return rt


def test_task_list_shows_the_real_task_with_goal_actions_and_traces(tmp_path):
    rt = build_rt(tmp_path, {"steps": [{"verb": "read_file", "args": {"path": str(tmp_path / "Documents" / "notes.txt")}}]})
    (tmp_path / "Documents" / "notes.txt").write_text("hello", encoding="utf-8")
    out = asyncio.run(rt.handle_command("read my notes", lang="en"))
    assert out["state"] == "completed"
    listed = rt.handle_task_list({})
    assert listed["tasks"][0]["goal"] == "read my notes"
    assert listed["tasks"][0]["state"] == "completed"
    assert listed["tasks"][0]["ended_at"] is not None
    assert listed["tasks"][0]["actions"] == 1 and listed["tasks"][0]["actions_ok"] == 1
    detail = rt.handle_task_list({"task_id": out["task_id"]})
    assert detail["task"]["goal"] == "read my notes"
    assert detail["task"]["steps"][0]["title"] == "read_file"
    stages = [e["event_type"] for e in detail["task"]["events"]]
    assert "received" in stages and "completed" in stages


def test_task_list_unknown_id_and_bad_limits_fail_honestly(tmp_path):
    rt = build_rt(tmp_path, {"steps": []})
    with pytest.raises(AuraError):
        rt.handle_task_list({"task_id": "nope"})
    with pytest.raises(AuraError):
        rt.handle_task_list({"limit": 0})
    with pytest.raises(AuraError):
        rt.handle_task_list({"task_id": "  "})


def test_task_list_is_a_registered_contract_op():
    spec = json.loads((ROOT / "contracts" / "ipc.schema.json").read_text(encoding="utf-8"))
    ops = spec["properties"]["op"]["enum"]
    assert "TaskList" in ops


def test_schema_migration_v5_adds_the_goal_column(tmp_path):
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    assert store.version() == 8          # v13.24: +memory_embeddings (v13.20: recipes/reminders)
    cols = [r["name"] for r in store.conn.execute("PRAGMA table_info(tasks)")]
    assert "goal" in cols
    tables = {r[0] for r in store.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"recipes", "reminders", "memory_embeddings"} <= tables


# ── 7. YouTube playback confirmation ────────────────────────────────────────

def test_playback_confirmation_true_when_the_chrome_title_shows_the_song(monkeypatch):
    # v13.14: confirmation comes from the FOREGROUND Chrome title (the system
    # browser the P0 activation brought forward) — AURA has no own tabs anymore.
    from myagent.tools.executor import TOOLS  # noqa: F401 — registration sanity
    monkeypatch.setattr(
        "myagent.perception.events.windows_foreground",
        lambda: "রূপসাগর — full song - YouTube - Google Chrome")
    monkeypatch.setattr("myagent.tools.media._fetch_first_watch", lambda q: None)

    class FakeLauncher:
        def start_uri(self, url):
            return {"uri": url, "shell_accepted": True,
                    "activation": {"success": True, "foreground": True,
                                   "activated_title": "x - YouTube - Google Chrome"}}

    class FixedResearcher:
        def search_web(self, q, max_results=8):
            return {"rows": [{"url": "https://www.youtube.com/watch?v=abc123",
                              "title": "রূপসাগর — full song"}]}

    ex = Executor(engine=PolicyEngine(allow_roots=(ROOT,)))
    ex.research = FixedResearcher()
    ex.launcher = FakeLauncher()
    out = ex.execute("play_youtube", {"query": "রূপসাগর"})
    assert out.data["playing_confirmed"] is True
    assert out.data["playing_tab_title"].startswith("রূপসাগর")


def test_playback_unconfirmed_is_said_plainly_never_claimed(monkeypatch):
    monkeypatch.setattr("myagent.perception.events.windows_foreground", lambda: None)
    monkeypatch.setattr("myagent.tools.media._fetch_first_watch", lambda q: None)

    class FakeLauncher:
        def start_uri(self, url):
            return {"uri": url, "shell_accepted": True,
                    "activation": {"success": True, "foreground": True,
                                   "activated_title": "New Tab - Google Chrome"}}

    from myagent.tools.media import MediaLauncher  # noqa: F401

    ex = Executor(engine=PolicyEngine(allow_roots=(ROOT,)))
    ex.launcher = FakeLauncher()
    out = ex.execute("play_youtube", {"query": "কোনো গান"})
    assert out.data["playing_confirmed"] is False
    assert "could not be confirmed" in out.data["playback_note"]
