"""P1 — error recovery: one bounded retry for a safe transient failure, nothing else.

The recovery policy is a pure decision function (unit-tested below) plus its wiring in
`Runtime._run_with_recovery`: a retryable failure may repeat the *failed* step exactly
once, only when the contract says repeating the verb cannot double-apply an effect, and
completed steps are never re-run.
"""
import asyncio
import json
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code, ToolFailed
from myagent.orchestration.agent_prefs import save_agent_prefs
from myagent.orchestration.recovery import Recovery
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Evidence

READ_SPEC = {"idempotent": True, "riskClass": "R0"}
VOL_SPEC = {"idempotent": False, "riskClass": "R1"}
WRITE_SPEC = {"idempotent": False, "riskClass": "R2"}


def test_retry_matrix_matches_the_contract():
    rec = Recovery()
    transient = AuraError("deadline", code=Code.E_TIMEOUT, retryable=True)
    permanent = ToolFailed("no backend")

    # transient + idempotent verb: one bounded retry
    assert rec.allow_retry(transient, READ_SPEC, attempt=1) is True
    assert rec.allow_retry(transient, READ_SPEC, attempt=2) is False   # MAX_ATTEMPTS

    # transient + side-effecting but local-reversible (R1): retry is safe
    assert rec.allow_retry(transient, VOL_SPEC, attempt=1) is True
    # transient + R2 (needs a human): never repeat automatically
    assert rec.allow_retry(transient, WRITE_SPEC, attempt=1) is False
    # non-retryable errors are final on the first failure
    assert rec.allow_retry(permanent, READ_SPEC, attempt=1) is False
    # no contract spec → no guess
    assert rec.allow_retry(transient, None, attempt=1) is False


class FlakyExecutor:
    """Stands in for the real Executor: counts calls, fails while `failures` remain."""

    def __init__(self, failures: int, error_factory=None):
        self.failures = failures
        self.error_factory = error_factory or (
            lambda: AuraError("deadline exceeded", code=Code.E_TIMEOUT, retryable=True))
        self.calls: list[str] = []
        self.outbox = SimpleNamespace(store=None)

    def execute(self, verb, args, *, approval=None, untrusted_source=False):
        self.calls.append(verb)
        if len(self.calls) <= self.failures:
            raise self.error_factory()
        return Evidence(verb=verb, ok=True, ms=1, verified=True, data={
            "path": args.get("path", ""), "bytes": 3, "sha256": "a" * 16 + "…", "text": "abc"})


def build(tmp_path, plan_payload, executor):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps(plan_payload), "model": "recorded"}),
                   encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                   executor=executor)


def run(coro):
    return asyncio.run(coro)


def test_retryable_failure_repeats_the_step_once_then_completes(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    (docs / "a.txt").write_text("abc", encoding="utf-8")
    ex = FlakyExecutor(failures=1)
    rt = build(tmp_path, {"steps": [{"verb": "read_file",
                                     "args": {"path": str(docs / "a.txt")}}]}, ex)
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "completed"
    assert len(ex.calls) == 2, "first attempt failed, one retry succeeded"
    stages = [r["stage"] for r in rt.store.replay(out["task_id"])]
    assert "retry" in stages
    # the retry is auditable: which verb, which code, which attempt
    retry_rows = [r for r in rt.store.replay(out["task_id"]) if r["stage"] == "retry"]
    assert retry_rows[0]["data"]["code"] == "E_TIMEOUT"
    assert retry_rows[0]["data"]["attempt"] == 2


def test_retry_exhaustion_fails_honestly_after_one_retry(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    (docs / "a.txt").write_text("abc", encoding="utf-8")
    ex = FlakyExecutor(failures=99)
    rt = build(tmp_path, {"steps": [{"verb": "read_file",
                                     "args": {"path": str(docs / "a.txt")}}]}, ex)
    # v13.26.16: the retry bound is the Settings → Agent limits pref now;
    # pin it to 1 retry so this test keeps asserting the same contract.
    save_agent_prefs(rt.store, {"max_replans": 1})
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed"
    assert out["error"]["code"] == "E_TIMEOUT"
    assert len(ex.calls) == Recovery.MAX_ATTEMPTS, "exactly one retry, then stop"
    rows = rt.audit.for_task(out["task_id"])
    assert [r["verdict"] for r in rows] == ["FAILED"]


def test_non_retryable_failure_is_final_on_the_first_attempt(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    (docs / "a.txt").write_text("abc", encoding="utf-8")
    ex = FlakyExecutor(failures=99, error_factory=lambda: ToolFailed("no audio backend"))
    rt = build(tmp_path, {"steps": [{"verb": "read_file",
                                     "args": {"path": str(docs / "a.txt")}}]}, ex)
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed" and out["error"]["code"] == "E_TOOL_FAILED"
    assert len(ex.calls) == 1, "a non-retryable error must not be repeated"
    stages = [r["stage"] for r in rt.store.replay(out["task_id"])]
    assert "retry" not in stages
    rows = rt.audit.for_task(out["task_id"])
    assert rows and rows[-1]["verdict"] == "FAILED"
    assert "E_TOOL_FAILED" in rows[-1]["result"]


def test_completed_steps_are_never_rerun_when_a_later_step_fails(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    (docs / "a.txt").write_text("abc", encoding="utf-8")
    (docs / "b.txt").write_text("abc", encoding="utf-8")

    class FailSecond(FlakyExecutor):
        def execute(self, verb, args, *, approval=None, untrusted_source=False):
            self.calls.append(verb)
            if "b.txt" in str(args.get("path", "")):
                raise ToolFailed("second step is broken")
            return Evidence(verb=verb, ok=True, ms=1, verified=True, data={
                "path": args.get("path", ""), "bytes": 3, "sha256": "a" * 16 + "…", "text": "abc"})

    ex = FailSecond(failures=0)
    rt = build(tmp_path, {"steps": [
        {"verb": "read_file", "args": {"path": str(docs / "a.txt")}},
        {"verb": "read_file", "args": {"path": str(docs / "b.txt")}},
    ]}, ex)
    out = run(rt.handle_command("দুটো ফাইলই পড়ো"))
    assert out["state"] == "failed"
    assert len(ex.calls) == 2, "step 1 ran once, step 2 ran once — nothing re-ran"
    assert len(out["results"]) == 1, "the completed step stays reported as completed"
