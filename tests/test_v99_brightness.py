"""v9.9 — the field screenshot: "britness kamao" → E_TIMEOUT.

What the screenshot proved (2026-12-23, user's own words "1.image-1.png problem"):
- "hi" answered instantly ("হাই! আমি ঠিক আছি…") — a LOCAL canned greeting, no network;
- "britness kamao" died with E_TIMEOUT after minutes — it matched NO local intent
  (no brightness family existed; "kamao" was not a known action word either), so
  it waited on a cloud model that takes 25-60s+ on this user's network — and even
  then AURA had no brightness verb to plan.

Pins here:
1. set_brightness exists as a real R1 verb with honest OS-backed evidence;
2. "britness kamao" (and friends: Bangla script, romanized, typos, "আলো কমাও",
   "brightness 50") plan LOCALLY — zero network — the exact screenshot input works;
3. romanized volume ("volume kamao") works locally too;
4. the timeout floor is 60s (v9.8's 10s floor guaranteed E_TIMEOUT on this network)
   and the user's configured Model ID leads the native chain and loses its
   'models/' prefix everywhere;
5. end to end: handle_command("britness kamao") completes OFFLINE with the new verb.
"""
from __future__ import annotations

import asyncio
import json
import pathlib

import pytest

from myagent.orchestration.local_intents import local_plan
from myagent.providers import router


# ── 1. the verb itself ──────────────────────────────────────────────────────
def test_set_brightness_is_a_contract_verb_r1_and_in_the_executor():
    import json as _json
    root = pathlib.Path(__file__).resolve().parent.parent
    schema = _json.loads((root / "contracts" / "tools.schema.json").read_text(encoding="utf-8"))
    spec = schema["x-verbs"]["set_brightness"]
    assert spec["riskClass"] == "R1"
    assert spec["verdict"] == "ALLOW" and spec["requiresApproval"] is False
    assert "set_brightness" in schema["properties"]["verb"]["enum"]
    from myagent.tools.executor import TOOLS
    assert "set_brightness" in TOOLS


def test_brightness_control_level_delta_and_honest_errors():
    from myagent.tools.brightness import BrightnessControl
    from myagent.errors import AuraError, ToolFailed

    class _Fake:
        def __init__(self, level=70): self.level = level
        def get_brightness(self): return self.level
        def set_brightness(self, level):
            self.level = max(0, min(100, level)); return self.level

    ctl = BrightnessControl(backend=_Fake())
    out = ctl.set_brightness(delta=-20)
    assert out == {"level": 50, "previous": 70, "requested_level": None,
                   "requested_delta": -20, "changed": True}
    out = ctl.set_brightness(level=90)
    assert out["level"] == 90 and out["previous"] == 50 and out["changed"] is True
    # clamping at the edges — the OS value is reported, never simulated
    out = ctl.set_brightness(delta=-90)
    assert out["level"] == 0 and out["changed"] is True

    with pytest.raises(AuraError):        # neither level nor delta
        ctl.set_brightness()
    with pytest.raises(AuraError):        # both at once
        ctl.set_brightness(level=10, delta=5)
    with pytest.raises(AuraError):        # delta 0 is not a change
        ctl.set_brightness(delta=0)
    with pytest.raises(AuraError):        # level outside 0..100
        ctl.set_brightness(level=101)
    with pytest.raises(ToolFailed):       # no backend: honest, names what's missing
        BrightnessControl().set_brightness(level=10)


def test_brightness_delta_never_escapes_0_100():
    from myagent.tools.brightness import BrightnessControl

    class _Fake:
        def __init__(self): self.level = 10
        def get_brightness(self): return self.level
        def set_brightness(self, level): self.level = level; return level

    ctl = BrightnessControl(backend=_Fake())
    assert ctl.set_brightness(delta=-100)["level"] == 0
    ctl2 = BrightnessControl(backend=type("F", (), {
        "level": 95, "get_brightness": lambda s: 95,
        "set_brightness": lambda s, l: l})())
    out = ctl2.set_brightness(delta=100)
    assert out["level"] == 100            # clamped, not 195


# ── 2. the exact screenshot words plan locally, offline ─────────────────────
def test_britness_kamao_is_the_screenshot_bug_and_now_plans_locally():
    plan = local_plan("britness kamao")          # the user's EXACT words
    assert plan is not None and plan.source == "local"
    assert len(plan.steps) == 1
    assert plan.steps[0].verb == "set_brightness"
    assert plan.steps[0].args == {"delta": -20}


@pytest.mark.parametrize("text,verb,args", [
    ("ব্রাইটনেস কমাও", "set_brightness", {"delta": -20}),
    ("brightness komao", "set_brightness", {"delta": -20}),
    ("brightnes koma", "set_brightness", {"delta": -20}),
    ("আলো কমাও", "set_brightness", {"delta": -20}),
    ("স্ক্রিনের আলো বাড়াও", "set_brightness", {"delta": 20}),
    ("brightness barao", "set_brightness", {"delta": 20}),
    ("ব্রাইটনেস বাড়াও", "set_brightness", {"delta": 20}),
    ("britness 50 koro", "set_brightness", {"level": 50}),
    ("ব্রাইটনেস ৩০ করো", "set_brightness", {"level": 30}),
    ("brightness 80", "set_brightness", {"level": 80}),
    ("volume kamao", "adjust_volume", {"delta": -20}),
    ("awaz komao", "adjust_volume", {"delta": -20}),
    ("ভলিউম কামাও", "adjust_volume", {"delta": -20}),
    ("volume barao", "adjust_volume", {"delta": 20}),
])
def test_brightness_and_romanized_volume_plan_locally(text, verb, args):
    plan = local_plan(text)
    assert plan is not None, f"{text!r} must plan locally — it used to need the cloud"
    assert plan.steps[0].verb == verb
    assert plan.steps[0].args == args


def test_negation_still_disarms_brightness():
    assert local_plan("ব্রাইটনেস কমিও না") is None
    assert local_plan("brightness komao na") is None   # 'na' negation token


def test_bare_words_without_action_do_not_false_positive():
    assert local_plan("আলো") is None
    assert local_plan("brightness") is None
    # "আলোচনা" starts with "আলো" but carries no action word — must NOT dim the screen
    assert local_plan("আলোচনা করো") is None


# ── 3. the runtime runs it end-to-end, fully offline ───────────────────────
def test_britness_kamao_runs_end_to_end_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    import myagent.net as net
    monkeypatch.setattr(net, "https_open", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("the network must never be touched for this command")))

    from myagent.wiring import build_runtime
    rt, _rep = build_runtime()

    class _FakeBrightness:
        def __init__(self): self.level = 70
        def get_brightness(self): return self.level
        def set_brightness(self, level): self.level = level; return level

    rt.executor.brightness = __import__("myagent.tools.brightness",
                                         fromlist=["BrightnessControl"]).BrightnessControl(
        backend=_FakeBrightness())

    out = asyncio.run(rt.handle_command("britness kamao", lang="bn"))
    assert out["state"] == "completed", out
    evidence = out["results"][0]
    assert evidence["verb"] == "set_brightness" and evidence["ok"] is True
    assert evidence["data"]["level"] == 50 and evidence["data"]["previous"] == 70
    assert evidence["verified"] is True      # the verifier's evidence pin accepts it


# ── 4. the model-call path can never be the silent 4-minute hang ───────────
def test_configured_model_id_is_bare_everywhere(monkeypatch, tmp_path):
    home = tmp_path / ".aura"
    home.mkdir()
    monkeypatch.setenv("AURA_HOME", str(home))
    (home / "provider_config.json").write_text(json.dumps({
        "endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
        "modelId": "models/gemini-3.5-flash-lite", "timeoutSeconds": 6}), encoding="utf-8")
    router._CONFIG_CACHE.clear()
    assert router.configured_model_id() == "gemini-3.5-flash-lite"
    p = router.OpenAiCompatProvider(api_key="k")
    assert p.model == "gemini-3.5-flash-lite"      # OpenAI-compat gets the bare id
    assert p.timeout == 60.0                        # floor, never their 6

    # native chain: their configured model FIRST, then catalog fallbacks
    g = router.GeminiProvider(api_key="k")
    seen = []
    monkeypatch.setattr(g, "_one_request_sync",
                        lambda model, msgs, jm, mt: (seen.append(model),
                                                     ('{"ok":1}', {}))[1])
    text, _raw, served = g._call_api_sync([router.Message(role="user", content="x")], False, 100)
    assert seen[0] == "gemini-3.5-flash-lite"      # configured first — never the default
    assert served == "gemini-3.5-flash-lite"


def test_native_chain_still_falls_back_when_configured_model_404s(monkeypatch, tmp_path):
    home = tmp_path / ".aura"
    home.mkdir()
    monkeypatch.setenv("AURA_HOME", str(home))
    (home / "provider_config.json").write_text(json.dumps({
        "modelId": "models/gemini-3.5-flash-lite"}), encoding="utf-8")
    router._CONFIG_CACHE.clear()
    g = router.GeminiProvider(api_key="k")
    tried = []

    def fake(model, msgs, jm, mt):
        tried.append(model)
        if model == "gemini-3.5-flash-lite":
            raise router._ModelGone
        return ("ok", {})

    monkeypatch.setattr(g, "_one_request_sync", fake)
    _t, _r, served = g._call_api_sync([router.Message(role="user", content="x")], False, 100)
    assert tried[0] == "gemini-3.5-flash-lite" and len(tried) >= 2
    assert served != "gemini-3.5-flash-lite"        # walked on to the catalog


def test_user_configured_timeout_below_floor_is_raised_not_obeyed_blindly(monkeypatch, tmp_path):
    home = tmp_path / ".aura"
    home.mkdir()
    monkeypatch.setenv("AURA_HOME", str(home))
    (home / "provider_config.json").write_text(json.dumps({"timeoutSeconds": 6}), encoding="utf-8")
    router._CONFIG_CACHE.clear()
    # their network log proves 25-35s healthy calls — 6s guarantees failure
    assert router.config_timeout(120.0) == 60.0
