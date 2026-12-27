"""v8.1 — the real-machine bug fixes, pinned so they can never come back.

Three defects found by replaying what the user actually types into the installed app:

1. memory add: "আমার নাম হৃদয় মনে রাখো" (the fact BEFORE the marker) planned
   nothing and lost the save offline — only "মনে রাখো …" (marker first) worked;
2. memory ask: "আমার নাম কী মনে আছে?" needed a live model just to read the
   user's own store, so offline it answered "no provider";
3. PC control: app aliases (word, calculator, powerpoint) did not match the
   launcher's allow-list keys (winword, calc, powerpnt) — and 16 executed verbs
   carried no verifier shape at all, so every successful run was reported
   "E_VERIFY_FAILED" (looked exactly like "PC control korte pare na").
"""
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.orchestration.local_intents import _APP_ALIASES, local_plan
from myagent.orchestration.verifier import Verifier
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.apps import ALLOW
from myagent.tools.executor import Executor


# ── 1) memory add: both word orders save the same fact ────────────────────────


def test_remember_fact_before_marker_saves():
    plan = local_plan("আমার নাম হৃদয় মনে রাখো")
    assert plan is not None
    step = plan.steps[0]
    assert step.verb == "remember_memory"
    assert step.args == {"text": "আমার নাম হৃদয়", "kind": "fact"}


def test_remember_marker_first_still_saves():
    plan = local_plan("মনে রাখো আমার নাম হৃদয়")
    assert plan is not None
    assert plan.steps[0].verb == "remember_memory"
    assert plan.steps[0].args["text"] == "আমার নাম হৃদয়"


def test_remember_rekho_variant_saves():
    plan = local_plan("হৃদয় নামটা মনে রেখো")
    assert plan is not None and plan.steps[0].verb == "remember_memory"
    assert "হৃদয়" in plan.steps[0].args["text"]


def test_remember_without_fact_plans_nothing():
    assert local_plan("শুধু মনে রাখো") is None


def test_remember_negation_stays_disarmed():
    assert local_plan("আমার নাম হৃদয় মনে রাখো না") is None


# ── 2) memory ask: "মনে আছে?" answers locally (read-only recall) ─────────────


def test_recall_question_plans_recall_memory():
    plan = local_plan("আমার নাম কী মনে আছে?")
    assert plan is not None
    step = plan.steps[0]
    assert step.verb == "recall_memory"
    assert "নাম" in step.args["query"]


def test_recall_wants_some_content_words():
    plan = local_plan("মনে আছে?")
    # a bare phrase is allowed through as an honest empty-result lookup, not a crash
    if plan is not None:
        assert plan.steps[0].verb == "recall_memory"


def test_recall_never_beats_remember():
    plan = local_plan("মনে রাখো আমার নাম হৃদয়")
    assert plan is not None and plan.steps[0].verb == "remember_memory"


def test_recall_negation_stays_disarmed():
    assert local_plan("আমার নাম মনে আছে না") is None


# ── 3a) PC control: aliases map to the launcher's real allow-list keys ────────


#: apps the launcher cannot own system-wide (store/user installs) keep an alias
#: but must fail with the honest allow-list message at execution, never silently
UNMAPPED = {"terminal", "camera", "copilot", "spotify"}


def test_every_launchable_alias_hits_the_allow_list():
    for alias, exe_id in _APP_ALIASES.items():
        if exe_id in UNMAPPED:
            continue
        assert exe_id in ALLOW, f"{alias!r} maps to {exe_id!r}, not in apps.ALLOW"


def test_bangla_app_commands_plan_real_allow_list_keys():
    for phrase, exe_id in (("ক্যালকুলেটর খোলো", "calc"),
                           ("ওয়ার্ড খোলো", "winword"),
                           ("পাওয়ারপয়েন্ট খোলো", "powerpnt"),
                           ("টাস্কম্যানেজার খোলো", "taskmgr"),
                           ("পেইন্ট খোলো", "mspaint")):
        plan = local_plan(phrase)
        assert plan is not None, phrase
        assert plan.steps[0].args == {"exe_id": exe_id}, phrase


def test_allow_list_knows_powerpoint():
    assert "powerpnt" in ALLOW


# ── 3b) executed verbs must VERIFY — 16 shapes were missing entirely ─────────


def _ev(verb: str, data: dict) -> dict:
    return {"ok": True, "verified": True, "verb": verb, "ms": 3, "data": data}


_SHAPES = {
    "remember_memory": {"memory_id": "m1", "text": "আমার নাম হৃদয়", "kind": "fact", "saved": True},
    "forget_memory": {"forgotten": True, "memory_id": "m1", "text": "x"},
    "recall_memory": {"query": "নাম", "count": 1,
                      "rows": [{"id": "m1", "kind": "fact", "text": "x"}]},
    "adjust_volume": {"level": 55, "previous": 45, "requested_delta": 10, "applied_delta": 10},
    "play_youtube": {"url": "https://www.youtube.com/watch?v=a", "query": "গান",
                     "found_video": True, "title": "t", "search_error": None,
                     "shell_accepted": True, "playing_confirmed": False,
                     "playback_note": "the player was started; playback could not be confirmed yet"},
    "list_browser_tabs": {"windows": [{"title": "Chrome", "tabs": ["t1"]}],
                          "count": 1, "window_filter": None},
    "get_weather": {"location": "Dhaka", "country": "BD", "temp_c": 28, "feels_like_c": 31,
                    "desc": "Sunny", "humidity": 60, "wind_kph": 9},
    "media_control": {"action": "play_pause", "sent": True, "source": "user32"},
    "close_browser_tab": {"window": "Chrome", "tab": "current", "keys_sent": "^{w}",
                          "selected_first": False, "tab_still_listed": None,
                          "tabs_before": 2, "tabs_after": 1,
                          "note": "Ctrl+W sent to your Chrome (system browser)"},
    "switch_browser_tab": {"window": "Chrome", "direction": "next", "keys": "^({TAB})",
                           "switched": True},
    "system_doctor": {"ok": True, "problems": [], "checks": [{"name": "os", "ok": True}],
                      "summary": "সব ঠিক আছে"},
    "connect_wifi": {"ssid": "Home", "connected": True, "connected_ssid": "Home",
                     "source": "netsh"},
    "list_wifi_networks": {"networks": [{"ssid": "a"}], "connected_ssid": "a",
                           "count": 1, "source": "netsh"},
    "take_screenshot": {"path": "C:\\a\\s.png", "width": 100, "height": 80, "bytes": 1234},
    "record_screen": {"path": "C:\\a\\r.mp4", "frames": 60, "seconds": 7.5,
                      "mime": "video/mp4"},
    "explain_screenshot": {"description": "একটা জানালা", "path": "C:\\a\\s.png",
                           "label": "AI-উৎপন্ন বর্ণনা"},
}


def test_all_previously_unverified_verbs_now_verify_ok():
    v = Verifier()
    for verb, data in _SHAPES.items():
        got = v.verify(_ev(verb, dict(data)))
        assert got.ok, f"{verb}: {got.reason}"


def test_missing_evidence_still_refuses():
    v = Verifier()
    broken = dict(_SHAPES["remember_memory"])
    del broken["saved"]
    assert not v.verify(_ev("remember_memory", broken)).ok


def test_bad_screenshot_geometry_still_refuses():
    v = Verifier()
    bad = dict(_SHAPES["take_screenshot"])
    bad["width"] = True
    assert not v.verify(_ev("take_screenshot", bad)).ok


# ── end to end: the exact phrases the user reported, offline ─────────────────


class _NoProvider:
    name = "gemini"
    model = "gemini-3.8-flash"

    def configured(self):
        return False

    async def complete(self, messages, **kw):  # pragma: no cover - never called
        raise AssertionError("a local intent must not reach the model")


def _runtime(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([_NoProvider()]), store=store, engine=eng,
                   executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))


def test_user_report_memory_add_completes_offline(tmp_path):
    rt = _runtime(tmp_path)
    out = asyncio.run(rt.handle_command("মনে রাখো আমার নাম হৃদয়"))
    assert out["state"] == "completed", out.get("error")
    assert [m["text"] for m in rt.memory_manager.list()] == ["আমার নাম হৃদয়"]


def test_user_report_memory_add_natural_order_completes_offline(tmp_path):
    rt = _runtime(tmp_path)
    out = asyncio.run(rt.handle_command("আমার নাম হৃদয় মনে রাখো"))
    assert out["state"] == "completed", out.get("error")
    assert [m["text"] for m in rt.memory_manager.list()] == ["আমার নাম হৃদয়"]


def test_user_report_memory_ask_answers_offline(tmp_path):
    rt = _runtime(tmp_path)
    rt.memory_manager.remember("আমার নাম হৃদয়", consent=True)
    out = asyncio.run(rt.handle_command("আমার নাম কী মনে আছে?"))
    assert out["state"] == "completed", out.get("error")
    rows = out["results"][0]["data"]["rows"]
    assert any("হৃদয়" in r["text"] for r in rows)
