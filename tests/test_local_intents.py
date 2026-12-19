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
    }
    for text, (verb, args) in cases.items():
        plan = local_plan(text)
        assert plan is not None, f"expected a local plan for {text!r}"
        assert [(s.verb, s.args) for s in plan.steps] == [(verb, args)], text
        assert plan.source == "local"


def test_richer_utterances_stay_with_the_model():
    for text in [
        "ইউটিউবে গিয়ে আমার ভিডিওগুলো দেখাও",   # mentions YouTube but is not "open YouTube"
        "ইউটিউব বন্ধ করো",                        # close ≠ open
        "সেটিংসে ওয়াইফাই বন্ধ করো",              # a state change, not "open Settings"
        "পুরনো রিপোর্টটা ঝুলে ফেলো",              # real planning work
        "hi AURA",                                 # conversation, not a mechanical command
        "লিখে রাখো",
        "এই লিংকটা খোলো https://example.com/x",    # extra content around the link
    ]:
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
