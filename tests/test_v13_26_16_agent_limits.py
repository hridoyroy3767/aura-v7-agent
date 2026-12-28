"""v13.26.16 — Settings → Agent limits is real, not a demo.

Audit verdict (option by option, UI → shim → runtime):
  - Concurrent tasks: saved, read by nobody; the actual cap was the IPC
    Bridge's hardcoded ``max_concurrent = 4`` semaphore. Now the pref feeds
    a resizable limiter, read per call.
  - Max replans per task: saved, read by nobody; the actual bound was
    Recovery.MAX_ATTEMPTS = 2 (one retry). Now the pref is the per-task
    retry budget (0 = never retry), honored by _run_with_recovery.
  - Concurrent sub-agents: NO sub-agent engine exists in this build (the
    frontend list is honestly empty, Python has no delegation). The field
    is now disabled in Settings with that stated plainly; the value is
    stored+clamped for the day delegation ships — never silently faked.

Legacy paths stay intact: Recovery without the pref keeps MAX_ATTEMPTS
semantics, Bridge without a prefs loader keeps max_concurrent = 4.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from myagent.api.ipc import Bridge, _DynamicLimiter
from myagent.errors import AuraError, Code
from myagent.orchestration.agent_prefs import (DEFAULT_AGENT_PREFS,
                                               load_agent_prefs,
                                               save_agent_prefs)
from myagent.orchestration.recovery import Recovery
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Evidence

READ_SPEC = {"idempotent": True, "riskClass": "R0"}


@pytest.fixture()
def store(tmp_path):
    return Store(tmp_path / "agent.db")


# ── prefs ───────────────────────────────────────────────────────────────────
def test_defaults_and_round_trip(store):
    assert load_agent_prefs(store) == DEFAULT_AGENT_PREFS
    assert load_agent_prefs(None) == DEFAULT_AGENT_PREFS
    saved = save_agent_prefs(store, {"max_concurrent_tasks": 5, "max_replans": 0})
    assert saved == {"max_concurrent_tasks": 5, "max_concurrent_subagents": 2,
                     "max_replans": 0}
    assert load_agent_prefs(store) == saved


def test_sanitize_clamps_to_the_ui_ranges(store):
    saved = save_agent_prefs(store, {"max_concurrent_tasks": 99,
                                     "max_concurrent_subagents": 0,
                                     "max_replans": 99})
    assert saved == {"max_concurrent_tasks": 8, "max_concurrent_subagents": 1,
                     "max_replans": 6}
    saved = save_agent_prefs(store, {"max_concurrent_tasks": "many",
                                     "max_replans": -4})
    assert saved["max_concurrent_tasks"] == 3   # garbage → default, not 0
    assert saved["max_replans"] == 0            # below-range clamps to min
    saved = save_agent_prefs(store, {"max_replans": True})
    assert saved["max_replans"] == 2            # bool is not a number


# ── Recovery bound ──────────────────────────────────────────────────────────
def test_allow_retry_honors_max_replans():
    rec = Recovery()
    flaky = AuraError("deadline", code=Code.E_TIMEOUT, retryable=True)
    # legacy (no pref): exactly one retry, as before
    assert rec.allow_retry(flaky, READ_SPEC, attempt=1) is True
    assert rec.allow_retry(flaky, READ_SPEC, attempt=2) is False
    # 0 retries: never repeat
    assert rec.allow_retry(flaky, READ_SPEC, attempt=1, max_replans=0) is False
    # 2 retries: attempts 1 and 2 may repeat, 3 stops
    assert rec.allow_retry(flaky, READ_SPEC, attempt=1, max_replans=2) is True
    assert rec.allow_retry(flaky, READ_SPEC, attempt=2, max_replans=2) is True
    assert rec.allow_retry(flaky, READ_SPEC, attempt=3, max_replans=2) is False


# ── Bridge limiter ──────────────────────────────────────────────────────────
def test_bridge_current_limit_sources():
    assert Bridge()._current_limit() == 4                       # legacy default
    assert Bridge(max_concurrent=2)._current_limit() == 2
    assert Bridge(prefs_loader=lambda: {"max_concurrent_tasks": 7})._current_limit() == 7
    assert Bridge(prefs_loader=lambda: {"max_concurrent_tasks": 99})._current_limit() == 8
    def boom(): raise RuntimeError("store gone")
    assert Bridge(prefs_loader=boom)._current_limit() == 4      # broken loader → fallback


def test_dynamic_limiter_blocks_and_wakes_on_resize():
    async def scenario():
        lim = _DynamicLimiter(1)
        await lim.acquire()
        waiter = asyncio.create_task(lim.acquire())
        await asyncio.sleep(0.05)
        assert not waiter.done(), "second caller must wait at cap 1"
        await lim.set_maximum(2)                                 # raise the cap…
        await asyncio.wait_for(waiter, timeout=2)                # …waiter wakes
        assert lim._in_use == 2
        await lim.release()
        await lim.release()
        # lowering back down: a new caller waits until a slot frees
        await lim.set_maximum(1)
        await lim.acquire()
        blocked = asyncio.create_task(lim.acquire())
        await asyncio.sleep(0.05)
        assert not blocked.done()
        await lim.release()
        await asyncio.wait_for(blocked, timeout=2)
        await lim.release()

    asyncio.run(scenario())


# ── Runtime per-task budget (end to end through handle_command) ─────────────
class FlakyExecutor:
    def __init__(self, failures):
        self.failures = failures
        self.calls = []
        from types import SimpleNamespace
        self.outbox = SimpleNamespace(store=None)

    def execute(self, verb, args, *, approval=None, untrusted_source=False):
        self.calls.append(verb)
        if len(self.calls) <= self.failures:
            raise AuraError("deadline exceeded", code=Code.E_TIMEOUT, retryable=True)
        return Evidence(verb=verb, ok=True, ms=1, verified=True, data={
            "path": args.get("path", ""), "bytes": 3, "sha256": "a" * 16 + "…",
            "text": "abc"})


def _runtime(tmp_path, executor, prefs=None):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    (docs / "a.txt").write_text("abc", encoding="utf-8")
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps({"steps": [
        {"verb": "read_file", "args": {"path": str(docs / "a.txt")}}]}),
        "model": "recorded"}), encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    if prefs is not None:
        save_agent_prefs(store, prefs)
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([FixtureProvider(fix)]), store=store,
                   engine=eng, executor=executor)


def test_replan_budget_zero_never_retries(tmp_path):
    ex = FlakyExecutor(failures=99)
    rt = _runtime(tmp_path, ex, {"max_replans": 0})
    out = asyncio.run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed"
    assert len(ex.calls) == 1                       # one try, no retry
    stages = [r["stage"] for r in rt.store.replay(out["task_id"])]
    assert "retry" not in stages


def test_replan_budget_two_retries_twice_then_stops(tmp_path):
    ex = FlakyExecutor(failures=99)
    rt = _runtime(tmp_path, ex, {"max_replans": 2})
    out = asyncio.run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed"
    assert len(ex.calls) == 3                       # try + 2 retries
    retries = [r for r in rt.store.replay(out["task_id"]) if r["stage"] == "retry"]
    assert [r["data"]["attempt"] for r in retries] == [2, 3]
    assert retries[-1]["data"]["replans_used"] == 2  # the per-task budget, spent


def test_default_replans_two_succeeds_after_two_failures(tmp_path):
    ex = FlakyExecutor(failures=2)                  # fail, fail, then succeed
    rt = _runtime(tmp_path, ex)                     # defaults: max_replans = 2
    out = asyncio.run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "completed"
    assert len(ex.calls) == 3


def test_wire_sets_bridge_prefs_loader(tmp_path):
    ex = FlakyExecutor(failures=0)
    rt = _runtime(tmp_path, ex, {"max_concurrent_tasks": 6})
    bridge = Bridge()
    rt.wire(bridge)
    assert bridge.prefs_loader is not None
    assert bridge._current_limit() == 6
    save_agent_prefs(rt.store, {"max_concurrent_tasks": 1})
    assert bridge._current_limit() == 1             # live: next call re-reads
