"""v7.1.3 — local-first intents: open YouTube / Settings / status without a cloud model.

The user's network could not reach the text planner's endpoint, so "ইউটিউব খোলো" ended in
E_TIMEOUT even though opening a browser needs no intelligence. These tests pin both halves
of the contract: pure commands answer locally (and still through the policy gate), while
anything richer stays with the model.
"""
import asyncio
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.orchestration.local_intents import local_plan
from myagent.orchestration.planner import Planner
from myagent.policy.policy import PolicyEngine, Verdict, load_registry
from myagent.providers.router import Completion, Message, Router

ROOT = pathlib.Path(tempfile.gettempdir()) / "aura_test_local_intents"
ROOT.mkdir(parents=True, exist_ok=True)


def test_pure_open_and_status_requests_map_locally():
    cases = {
        # Bengali imperatives, with and without particles
        "ইউটিউব খোলো": ("open_url", {"url": "https://www.youtube.com"}),
        "ইউটিউব ওপেন করো": ("open_url", {"url": "https://www.youtube.com"}),
        "ইউটিউব খোলো দাও": ("open_url", {"url": "https://www.youtube.com"}),
        "ইউটিউব চালু করো": ("open_url", {"url": "https://www.youtube.com"}),
        # v7.2: real speech carries pronouns and politeness — the exact reason the
        # user's "তুমি ইউটিউব ওপেন কর" fell through to the unreachable model.
        "তুমি ইউটিউব ওপেন কর": ("open_url", {"url": "https://www.youtube.com"}),
        "আপনি ইউটিউব খোলো": ("open_url", {"url": "https://www.youtube.com"}),
        "প্লিজ ইউটিউব খুলে দাও": ("open_url", {"url": "https://www.youtube.com"}),
        "ইউটিউব ওপেন করবে": ("open_url", {"url": "https://www.youtube.com"}),
        "জরা সেটিংস খুলে দাও": ("open_windows_settings", {}),
        # English imperatives
        "open youtube": ("open_url", {"url": "https://www.youtube.com"}),
        "OPEN YOUTUBE": ("open_url", {"url": "https://www.youtube.com"}),
        "please open youtube": ("open_url", {"url": "https://www.youtube.com"}),
        # explicit links, with and without an imperative around them
        "https://example.com/a": ("open_url", {"url": "https://example.com/a"}),
        "open https://example.com/a": ("open_url", {"url": "https://example.com/a"}),
        # Settings (no section → home) — the user's second blocked command
        "সেটিং ওপেন কর": ("open_windows_settings", {}),
        "সেটিংস খোলো": ("open_windows_settings", {}),
        "settings খোলো": ("open_windows_settings", {}),
        "open settings": ("open_windows_settings", {}),
        # status — a pure local read
        "অবস্থা": ("get_system_status", {}),
        "স্ট্যাটাস দেখাও": ("get_system_status", {}),
        "status": ("get_system_status", {}),
        "system status": ("get_system_status", {}),
        # v7.2 volume family ("ভলিউম কম করো")
        "ভলিউম কম করো": ("adjust_volume", {"delta": -20}),
        "ভলিউম বাড়াও": ("adjust_volume", {"delta": 20}),
        "ভলিউম ৩০ কম করো": ("adjust_volume", {"delta": -30}),
        "ভলিউম ৫০ করো": ("set_volume", {"level": 50}),
        "মিউট করো": ("set_mute", {"muted": True}),
        "সাউন্ড বন্ধ করো": ("set_mute", {"muted": True}),
        "ভলিউম আনমিউট করো": ("set_mute", {"muted": False}),
        "ভলিউম কত": ("get_volume", {}),
        # v7.2 song family ("অমুক গানটা চালাও")
        "ইউটিউবে অমুক গানটা চালাও": ("play_youtube", {"query": "অমুক"}),
        "রূপসাগর গান চালাও": ("play_youtube", {"query": "রূপসাগর"}),
        "play tahsan song on youtube": ("play_youtube", {"query": "tahsan"}),
        "ইউটিউব চালাও": ("open_url", {"url": "https://www.youtube.com"}),
        # v7.2 tab inventory ("ট্যাবগুলো দেখাও")
        "ট্যাবগুলো দেখাও": ("list_browser_tabs", {}),
        "কতগুলো ট্যাব আছে": ("list_browser_tabs", {}),
        "ব্রাউজার ট্যাব লিস্ট": ("list_browser_tabs", {}),
        # v7.3 weather / capture / radios / google (ADR-029)
        "আজকের আবহাওয়া কি": ("get_weather", {}),
        "সাতক্ষীরার আবহাওয়া কেমন": ("get_weather", {"location": "সাতক্ষীরা"}),
        "ওয়েদার বলো": ("get_weather", {}),
        "স্ক্রিনশট নাও": ("take_screenshot", {}),
        "একটা স্ক্রিনশট তোলো": ("take_screenshot", {}),
        "ওয়াইফাই চালু করো": ("set_wifi_state", {"enabled": True}),
        "ওয়াইফাই বন্ধ করো": ("set_wifi_state", {"enabled": False}),
        "ব্লুটুথ চালু করো": ("set_bluetooth_state", {"enabled": True}),
        "google search weather dhaka": ("open_url", {"url": "https://www.google.com/search?q=weather+dhaka"}),
    }
    for text, (verb, args) in cases.items():
        plan = local_plan(text)
        assert plan is not None, f"expected a local plan for {text!r}"
        assert [(s.verb, s.args) for s in plan.steps] == [(verb, args)], text
        assert plan.source == "local"


def test_v791_romanized_chit_chat_answers_offline():
    # "ki koro" / "kemon acho" are conversation, not commands — they must answer
    # instantly and locally, with no plan steps and no provider round-trip.
    cases = {
        "hi": "I am here and ready",
        "hello": "I am here and ready",
        "ki koro": "ready for you",
        "kemon acho": "doing well",
        "dhonnobad": "Always here",
    }
    for goal, needle in cases.items():
        p = local_plan(goal)
        assert p is not None, goal
        assert p.steps == [] and p.question and needle in p.question, goal
    # one word outside the chatter vocabulary disarms it entirely — the model keeps it
    assert local_plan("hi qwertyuiop") is None


def test_richer_utterances_stay_with_the_model():
    for text in [
        "ইউটিউবে গিয়ে আমার ভিডিওগুলো দেখাও",   # mentions YouTube but is not "open YouTube"
        "ইউটিউব বন্ধ করো",                        # close ≠ open
        "সেটিংসে ওয়াইফাই বন্ধ করো",              # a state change, not "open Settings"
        "পুরনো রিপোর্টটা ঝুলে ফেলো",              # real planning work
        "hi AURA",                                 # conversation, not a mechanical command
        "লিখে রাখো",
        "এই লিংকটা খোলো https://example.com/x",    # extra content around the link
        "ট্যাব বন্ধ করো",                          # closing tabs is planning work
    ]:
        assert local_plan(text) is None, f"{text!r} must stay with the model"


def test_a_negation_anywhere_disarms_every_local_path():
    for text in [
        "ইউটিউব খোলো না",                          # "don't open YouTube"
        "ভলিউম কম করো না",
        "ওই গানটা চালাও না",
    ]:
        assert local_plan(text) is None, f"{text!r} is a refusal — the model must handle it"


def test_v73_multi_step_and_negative_shapes():
    # "ওয়াইফাই কানেকশন করো" — open the settings page AND flip the radio; the gate
    # still asks for the R2 step.
    plan = local_plan("ওয়াইফাই কানেকশন করো")
    assert plan is not None
    assert [(s.verb, s.args) for s in plan.steps] == [
        ("open_windows_settings", {"section": "wifi"}),
        ("set_wifi_state", {"enabled": True}),
    ]
    # a short recording plan
    rec = local_plan("স্ক্রিন রেকর্ড কর")
    assert rec is not None and rec.steps[0].verb == "record_screen"
    assert rec.steps[0].args == {"seconds": 6}
    # writing about the weather, changing wifi inside Settings, showing a screenshot —
    # all of these stay with the model
    for text in ["আবহাওয়া নিয়ে রিপোর্ট লেখো", "সেটিংসে ওয়াইফাই বন্ধ করো", "স্ক্রিনশট দেখাও",
                 "ওয়াইফাই চালু করো না"]:
        assert local_plan(text) is None, f"{text!r} must stay with the model"


class _Boom:
    """A provider that fails the test if the planner dares to call it."""
    name = "boom"
    model = "boom"

    def configured(self) -> bool:
        return True

    async def complete(self, messages, *, json_mode=False, max_tokens=1024):
        raise AssertionError("the model must not be called for a local intent")


class _Scripted:
    name = "scripted"
    model = "scripted"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def configured(self) -> bool:
        return True

    async def complete(self, messages, *, json_mode=False, max_tokens=1024):
        self.calls += 1
        return Completion(text=json.dumps(self.payload), provider=self.name,
                          model=self.model, ms=1)


def _planner(provider) -> Planner:
    engine = PolicyEngine(allow_roots=(ROOT.resolve(),))
    return Planner(Router([provider]), engine, load_registry())


def test_local_intent_skips_the_model_but_still_goes_through_the_gate():
    planner = _planner(_Boom())
    result = asyncio.run(planner.plan("ইউটিউব খোলো"))
    assert result.provider == "local"
    assert [s.verb for s in result.steps] == ["open_url"]
    assert result.steps[0].decision.verdict is Verdict.ALLOW   # R1, no approval needed
    assert result.executable and result.denied == 0


def test_a_richer_request_still_reaches_the_model():
    provider = _Scripted({"steps": []})
    planner = _planner(provider)
    result = asyncio.run(planner.plan("ইউটিউবে গিয়ে ভিডিও দেখাও"))
    assert provider.calls == 1
    assert result.provider == "scripted"


def test_v74_screen_explain_family_and_its_negatives():
    """"স্ক্রিনে কি আছে" describes the screen; capture commands keep their own verbs."""
    from myagent.orchestration.local_intents import local_plan
    for text in ["স্ক্রিনে কি আছে", "স্ক্রিনশটের ব্যাখ্যা দাও", "স্ক্রিন দেখে বলো কি হচ্ছে"]:
        plan = local_plan(text)
        assert plan is not None and plan.steps[0].verb == "explain_screenshot", text
    for text in ["স্ক্রিনে কি আছে না", "স্ক্রিনশট নাও", "স্ক্রিন রেকর্ড কর"]:
        plan = local_plan(text)
        assert plan is None or plan.steps[0].verb != "explain_screenshot", text


def test_v792_use_verb_and_named_profile_open_offline():
    """"ক্রোম ইউজ করো" and "হৃদয় রায় প্রোফাইলে ক্রোম খোলো" never need the model."""
    from myagent.orchestration.local_intents import local_plan
    plan = local_plan("ক্রোম ইউজ করো")                       # "use" family, v7.9.2
    assert plan is not None and plan.steps[0].args["exe_id"] == "chrome"
    plan = local_plan("হৃদয় রায় প্রোফাইলে ক্রোম খোলো")
    assert plan is not None
    assert (plan.steps[0].verb, plan.steps[0].args) == (
        "open_app", {"exe_id": "chrome", "profile": "হৃদয় রায়"})
    plan = local_plan("হৃদয়রায় প্রোফাইলে ক্রোম খোলো")          # joined name
    assert plan is not None and plan.steps[0].args.get("profile") == "হৃদয়রায়"
    # the profile stays optional: a plain open stays plain
    plan = local_plan("ক্রোম খোলো")
    assert plan is not None and plan.steps[0].args == {"exe_id": "chrome"}
