"""P1 — the action audit ledger: digested args, real approval ids, recorded failures.

Two regressions this file exists to hold:
* `actions.args_hash` used to be written as an empty string — it is now a real
  digest of the canonical arguments;
* the human-approved action (the row an auditor cares about most) was never
  inserted at all — it now is, carrying its `approval_id`.
And the security property: raw arguments (file contents, message bodies) must
never reach the ledger — only their sha256.
"""
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.diagnostics.audit import AuditLog, args_digest
from myagent.policy.policy import PolicyEngine
from myagent.providers.router import FixtureProvider, Router
from myagent.runtime import Runtime
from myagent.storage.db import Store, Vault
from myagent.tools.executor import Executor


def test_args_digest_is_order_independent_and_content_specific():
    a = args_digest({"path": "/x/y.txt", "level": 30})
    b = args_digest({"level": 30, "path": "/x/y.txt"})
    assert a == b, "key order must not change the digest"
    assert a != args_digest({"path": "/x/y.txt", "level": 31})
    assert len(a) == 64 and all(c in "0123456789abcdef" for c in a)


def test_record_and_failure_rows_roundtrip(tmp_path):
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    audit = AuditLog(store.conn)
    audit.record(task_id="t1", verb="read_file", args={"path": "/x"},
                 risk_class="R0", verdict="ALLOW", result={"bytes": 3}, ms=5)
    audit.record(task_id="t1", verb="write_file", args={"path": "/x", "content": "secret"},
                 risk_class="R2", verdict="ALLOW", approval_id="ap-1",
                 result={"sha256": "0" * 64}, ms=7)
    audit.record_failure(task_id="t1", verb="set_volume", args={"level": 30},
                         risk_class="R1", error={"code": "E_TOOL_FAILED", "message": "no backend"})
    rows = audit.for_task("t1")
    assert [r["verdict"] for r in rows] == ["ALLOW", "ALLOW", "FAILED"]
    assert rows[0]["args_hash"] == args_digest({"path": "/x"})
    assert rows[1]["approval_id"] == "ap-1"
    assert "E_TOOL_FAILED" in rows[2]["result"]
    # no raw argument text anywhere in the ledger
    blob = json.dumps([dict(r) for r in rows])
    assert "secret" not in blob and '"/x"' not in blob


def build(tmp_path, plan_payload):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    fix.write_text(json.dumps({"text": json.dumps(plan_payload), "model": "recorded"}),
                   encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))
    return rt, docs


def run(coro):
    return asyncio.run(coro)


def test_completed_task_ledger_row_has_a_real_args_hash(tmp_path):
    rt, docs = build(tmp_path, {"steps": [{"verb": "read_file",
                                           "args": {"path": str(tmp_path / "Documents" / "a.txt")}}]})
    (docs / "a.txt").write_text("hello", encoding="utf-8")
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "completed"
    rows = rt.audit.for_task(out["task_id"])
    assert len(rows) == 1
    assert rows[0]["args_hash"] == args_digest({"path": str(docs / "a.txt")})
    assert len(rows[0]["args_hash"]) == 64 and rows[0]["args_hash"] != ""


def test_approved_action_is_audited_with_its_approval_id(tmp_path):
    note = str(tmp_path / "Documents" / "note.md")
    rt, docs = build(tmp_path, {"steps": [{"verb": "write_file", "args": {
        "path": note, "content": "সুরক্ষিত লেখা"}}]})
    out = run(rt.handle_command("নোট লিখে রাখো"))
    assert out["state"] == "awaiting_approval"
    aid = out["approvals"][0]["approval_id"]
    # nothing may hit the ledger before the human decides
    assert rt.audit.for_task(out["task_id"]) == []
    res = rt.handle_confirm(aid, "approve")
    assert res["state"] == "completed"
    rows = rt.audit.for_task(out["task_id"])
    write_rows = [r for r in rows if r["verb"] == "write_file"]
    assert len(write_rows) == 1, "the approved action now gets its ledger row"
    assert write_rows[0]["approval_id"] == aid
    assert write_rows[0]["args_hash"] == args_digest(
        {"path": note, "content": "সুরক্ষিত লেখা"})
    # the file content itself never lands in the ledger
    blob = json.dumps([dict(r) for r in rows])
    assert "সুরক্ষিত লেখা" not in blob


def test_failed_step_is_recorded_as_a_failed_row(tmp_path):
    rt, docs = build(tmp_path, {"steps": [{"verb": "read_file",
                                           "args": {"path": str(tmp_path / "Documents" / "missing.txt")}}]})
    out = run(rt.handle_command("ফাইলটা পড়ো"))
    assert out["state"] == "failed"
    rows = rt.audit.for_task(out["task_id"])
    assert len(rows) == 1
    assert rows[0]["verdict"] == "FAILED"
    assert "E_TOOL_FAILED" in rows[0]["result"]
