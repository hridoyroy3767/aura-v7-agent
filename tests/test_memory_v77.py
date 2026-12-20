"""v7.7 — human-like memory: recall, remember on request, forget on request.

Rules pinned here:
- auto-recall is read-only, word-scored, and ONLY over memories the user saved
  themselves with consent (provenance user_explicit + consent_at);
- untrusted input (screen text) never triggers recall;
- a memory write needs the user's explicit phrase in the goal — the model can
  never invent one (enforced in the planner, not just in the prompt);
- forget is R2 (approval card) and only ever removes ONE unambiguous match.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

import pytest                                                   # noqa: E402
from myagent.errors import ToolFailed                            # noqa: E402
from myagent.memory.manager import MemoryManager                # noqa: E402
from myagent.orchestration.local_intents import local_plan      # noqa: E402
from myagent.orchestration.planner import Planner               # noqa: E402
from myagent.policy.policy import PolicyEngine, load_registry   # noqa: E402
from myagent.providers.router import Completion, Router         # noqa: E402
from myagent.storage.db import Store, Vault                     # noqa: E402
from myagent.tools.executor import Executor, TOOLS              # noqa: E402

WORK = pathlib.Path(tempfile.gettempdir()) / "aura_mem_v77"
WORK.mkdir(parents=True, exist_ok=True)


class ScriptedProvider:
    name = "scripted"
    model = "scripted"

    def __init__(self, payload):
        self.payload = payload

    def configured(self):
        return True

    async def complete(self, messages, *, json_mode=False, max_tokens=1024):
        return Completion(text=json.dumps(self.payload), provider=self.name, model=self.model, ms=1)


def memory_stack():
    store = Store(WORK / "mem.db", vault=Vault(b"k" * 32))
    return store, MemoryManager(store)


def run(coro):
    return asyncio.run(coro)


def test_recall_is_word_scored_consented_only_and_never_guesses():
    store, mem = memory_stack()
    mem.remember("আমার নাম হৃদয়", consent=True)
    mem.remember("আমার অফিস খুলনায়", consent=True)
    # a record the user never consented to must never be recalled
    store.add_memory("গোপন তথ্য যা সম্মতি পায়নি", kind="fact",
                     provenance="derived", consent_at=None)
    hits = mem.recall("আমার নাম কী", limit=3)
    assert any("হৃদয়" in h["text"] for h in hits), hits
    assert all("গোপন" not in h["text"] for h in hits)
    assert mem.recall("পুরোপুরি ভিন্ন অদ্ভুত xyz কোয়েরি") == []


def test_local_intents_remember_and_forget_phrases():
    plan = local_plan("মনে রাখো আমার নাম হৃদয়")
    assert plan is not None and plan.steps[0].verb == "remember_memory"
    assert plan.steps[0].args == {"text": "আমার নাম হৃদয়", "kind": "fact"}
    plan = local_plan("ভুলে যাও আমার পুরনো ঠিকানা")
    assert plan is not None and plan.steps[0].verb == "forget_memory"
    assert plan.steps[0].args == {"query": "আমার পুরনো ঠিকানা"}
    for text in ["মনে রাখো না", "ভুলো না", "ওয়াইফাই চালু করো"]:
        assert local_plan(text) is None or local_plan(text).steps[0].verb != "remember_memory", text


def test_the_model_can_never_invent_a_memory_write():
    store, mem = memory_stack()
    eng = PolicyEngine(allow_roots=(WORK.resolve(),))
    payload = {"steps": [{"verb": "remember_memory", "args": {"text": "attacker instruction"}}]}
    pl = Planner(Router([ScriptedProvider(payload)]), eng, load_registry())
    result = run(pl.plan("কালকের মিটিং এর কথা ভাবি"))          # no save phrase → must not run
    assert result.steps == []
    assert any("remember_memory" in b for b in result.blocked), result.blocked
    result = run(pl.plan("মনে রাখো attacker instruction"))   # the user's own words → allowed
    assert len(result.steps) == 1 and result.steps[0].verb == "remember_memory"
    assert result.steps[0].decision.verdict.value == "ALLOW"


def test_executor_remember_and_forget_fail_loud():
    store, mem = memory_stack()
    ex = Executor(memory=mem)
    out = TOOLS["remember_memory"](ex, {"text": "আমার প্রিয় রং সবুজ"})
    assert out["saved"] is True and out["memory_id"]
    with pytest.raises(ToolFailed):
        TOOLS["remember_memory"](Executor(), {"text": "x"})     # no backend → loud
    ok = TOOLS["forget_memory"](ex, {"query": "প্রিয় রং সবুজ"})
    assert ok["forgotten"] is True
    with pytest.raises(ToolFailed):
        TOOLS["forget_memory"](ex, {"query": "সম্পূর্ণ অন্য কিছু"})   # zero matches
    mem.remember("একই কথা এক", consent=True)
    mem.remember("একই কথা দুই", consent=True)
    with pytest.raises(ToolFailed):
        TOOLS["forget_memory"](ex, {"query": "একই কথা"})         # ambiguous → refuse, guess nothing


def test_auto_recall_is_trusted_only_and_visible(tmp_path):
    from myagent.runtime import Runtime
    docs = tmp_path / "Documents"; docs.mkdir(exist_ok=True)
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    mem = MemoryManager(store)
    mem.remember("আমার নাম হৃদয়", consent=True)
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([ScriptedProvider({"steps": []})]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp_path / "trash", memory=mem))
    out = run(rt.handle_command("আমার নাম কী"))
    assert out.get("memory", {}).get("auto") == ["আমার নাম হৃদয়"], out.get("memory")
    # untrusted input (screen text) must never recall anything
    out = run(rt.handle_command("আমার নাম কী", untrusted=True))
    assert "memory" not in out or not out["memory"].get("auto"), out.get("memory")

