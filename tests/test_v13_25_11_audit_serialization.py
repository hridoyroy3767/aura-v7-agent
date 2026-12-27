"""v13.25.11 — AuditLog serialization contract + memory overwrite tracking.

Root cause (verified in source): AuditLog.record stored `str(result)` —
a Python repr — while known_written_paths() read with json.loads, so on
a real database EVERY row failed to parse and AURA never recognized its
own files (the v13.25.10 conditional-overwrite exemption silently never
fired; v13.25.10's executor test used hand-made JSON rows and missed it).

These pins cover: the centralized serialize/deserialize/validate helpers,
legacy-repr compatibility via validated ast.literal_eval (never eval),
corrupt-row tolerance, and the full lifecycle through the REAL runtime
(AuditLog -> actions -> known_written_paths -> policy), which is the
integration v13.25.10 lacked.
"""
import asyncio
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.diagnostics.audit import (  # noqa: E402
    AuditLog, deserialize_action_result, serialize_action_result,
    validate_action_result,
)
from myagent.errors import AuraError  # noqa: E402
from myagent.policy.policy import PolicyEngine, Verdict  # noqa: E402
from myagent.storage.db import Store, Vault  # noqa: E402
from myagent.tools.executor import (  # noqa: E402
    Executor, known_written_paths, normalize_written_path, written_path_records,
)

ROOT = Path(__file__).resolve().parents[1]


# ── serialization contract ────────────────────────────────────────────────

def test_roundtrip_dict_list_nested_unicode_nulls():
    cases = [
        {"path": "C:/x.txt", "created": True, "n": None, "b": False, "num": 3.5},
        {"nested": {"a": [1, 2, {"b": "দুই"}]}, "path": "D:/ফাইল.txt"},
        [1, "two", None, {"k": True}],
        {"path": "with space/and-dash.txt"},
    ]
    for obj in cases:
        back = deserialize_action_result(serialize_action_result(obj))
        assert back == obj


def test_serialize_handles_path_and_datetime_objects():
    obj = {"path": Path("a/b.txt"), "at": datetime(2026, 12, 26, 10, 30)}
    back = deserialize_action_result(serialize_action_result(obj))
    assert back["path"] == str(Path("a/b.txt"))  # OS-native separators (\\ on Windows)
    assert back["at"] == "2026-12-26T10:30:00"


def test_deserialize_legacy_python_repr_and_garbage():
    legacy = str({"path": "C:\\Users\\x\\f.txt", "bytes": 12, "created": True})
    got = deserialize_action_result(legacy)
    assert got == {"path": "C:\\Users\\x\\f.txt", "bytes": 12, "created": True}
    assert deserialize_action_result("{not json, not python") is None
    assert deserialize_action_result("") is None
    assert deserialize_action_result(None) is None
    assert deserialize_action_result("12345") is None          # scalar: not a result
    assert deserialize_action_result("{'path': 'x.txt', 'unclosed") is None
    # eval-shaped payloads are NEVER executed — literal_eval rejects calls
    assert deserialize_action_result("__import__('os').name") is None
    assert deserialize_action_result("{'a': __import__('os')}") is None


def test_validate_action_result_shapes():
    assert validate_action_result({"a": 1}) is True
    assert validate_action_result([1, 2]) is True
    assert validate_action_result("str") is False
    assert validate_action_result({1: "x"}) is False
    assert validate_action_result(None) is False


def test_oversized_result_keeps_path_drops_body():
    big = {"path": "D:/big.txt", "text": "x" * 5000}
    back = deserialize_action_result(serialize_action_result(big))
    assert back == {"_truncated": True, "path": "D:/big.txt"}


# ── ledger level: writer and reader finally agree ─────────────────────────

def _store(tmp_path):
    return Store(tmp_path / "a.db", vault=Vault(b"k" * 32))


def test_auditlog_roundtrip_and_known_paths(tmp_path):
    store = _store(tmp_path)
    audit = AuditLog(store.conn)
    p = str(tmp_path / "doc.txt")
    audit.record(task_id="t1", verb="write_file", args={"path": p},
                 risk_class="R2", verdict="ALLOW",
                 result={"path": p, "bytes": 3, "created": True}, ms=5)
    raw = store.conn.execute("SELECT result FROM actions").fetchone()[0]
    assert deserialize_action_result(raw)["path"] == p      # stored AS JSON now
    assert known_written_paths(store, "write_file") == {normalize_written_path(p)}
    recs = written_path_records(store, "write_file")
    rec = recs[normalize_written_path(p)]
    assert rec["tool"] == "write_file" and rec["path"] == p
    assert isinstance(rec["action_id"], int) and rec["created_at"] > 0


def test_legacy_and_corrupt_rows_tolerated(tmp_path):
    store = _store(tmp_path)
    audit = AuditLog(store.conn)
    legacy_path = str(tmp_path / "legacy.txt")
    rows = [
        (legacy_path, str({"path": legacy_path, "bytes": 1})),          # pre-fix repr
        (str(tmp_path / "bad.txt"), "{currupt json"),                    # garbage
        (str(tmp_path / "fail.txt"), serialize_action_result({"path": str(tmp_path / "fail.txt")})),
    ]
    for i, (_p, raw) in enumerate(rows):
        verdict = "FAILED" if i == 2 else "ALLOW"
        store.conn.execute(
            "INSERT INTO actions(task_id,verb,args_hash,risk_class,verdict,"
            "result,ms,created_at) VALUES('t','write_file','h','R2',?,?,0,?)",
            (verdict, raw, 100.0 + i))
    store.conn.commit()
    known = known_written_paths(store, "write_file")
    assert normalize_written_path(legacy_path) in known      # legacy read back
    assert normalize_written_path(str(tmp_path / "fail.txt")) not in known
    assert len(known) == 1                                   # corrupt row skipped
    _ = audit


def test_path_normalization_relative_absolute_unicode(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert normalize_written_path("doc.txt") == \
        normalize_written_path(str(tmp_path / "doc.txt"))
    uni = tmp_path / "আমার ফাইল.txt"
    assert normalize_written_path(str(uni)).endswith("আমার ফাইল.txt")


@pytest.mark.skipif(os.name != "nt", reason="normcase is identity on POSIX; Windows semantics")
def test_path_normalization_case_on_windows(tmp_path):
    a = tmp_path / "Doc.TXT"
    b = tmp_path / "doc.txt"
    assert normalize_written_path(str(a)) == normalize_written_path(str(b))


def test_duplicate_paths_latest_provenance_wins(tmp_path):
    store = _store(tmp_path)
    audit = AuditLog(store.conn)
    p = str(tmp_path / "d.txt")
    for ts in (100.0, 200.0):
        store.conn.execute(
            "INSERT INTO actions(task_id,verb,args_hash,risk_class,verdict,"
            "result,ms,created_at) VALUES('t','write_file','h','R2','ALLOW',?,0,?)",
            (serialize_action_result({"path": p}), ts))
    store.conn.commit()
    recs = written_path_records(store, "write_file")
    assert len(recs) == 1
    assert recs[normalize_written_path(p)]["created_at"] == 200.0
    _ = audit


def test_concurrent_audit_writes_stay_parseable(tmp_path):
    store = _store(tmp_path)
    audit = AuditLog(store.conn)

    def work(n):
        for i in range(10):
            audit.record(task_id=f"t{n}", verb="write_file",
                         args={"path": f"{tmp_path}/{n}-{i}.txt"},
                         risk_class="R2", verdict="ALLOW",
                         result={"path": f"{tmp_path}/{n}-{i}.txt"}, ms=1)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(known_written_paths(store, "write_file")) == 40


# ── lifecycle through the real executor + audit + policy ──────────────────

def test_failed_write_never_becomes_known(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    store = _store(tmp_path)
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    ex.tool_results = store
    audit = AuditLog(store.conn)
    target = docs / "f.txt"
    target.write_text("v1", encoding="utf-8")
    # a refused overwrite (stale expect_sha256) — the runtime would record FAILED
    try:
        ex.execute("write_file", {"path": str(target), "content": "v2",
                                  "expect_sha256": "0" * 64})
        raise AssertionError("stale overwrite executed")
    except AuraError:
        audit.record_failure(task_id="t", verb="write_file", risk_class="R2",
                             args={"path": str(target)},
                             error={"code": "E_VERIFY_FAILED", "message": "changed"})
    assert known_written_paths(store, "write_file") == set()
    # user-created file: unknown ownership -> policy asks (CONFIRM)
    d = eng.decide("write_file", {"path": str(target), "content": "v2"},
                   tool_results={"write_file": known_written_paths(store, "write_file")})
    assert d.verdict is Verdict.CONFIRM


def test_executor_success_recorded_then_recognized(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    store = _store(tmp_path)
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    ex.tool_results = store
    audit = AuditLog(store.conn)
    target = docs / "made-by-aura.txt"
    # first creation (instant: new file), recorded exactly like the runtime does
    ev = ex.execute("write_file", {"path": str(target), "content": "v1"})
    audit.record(task_id="t", verb="write_file", args={"path": str(target)},
                 risk_class="R2", verdict="ALLOW", result=ev.data, ms=ev.ms)
    assert normalize_written_path(str(target)) in known_written_paths(store, "write_file")
    # second write: executor itself allows it now (known path), no approval
    ev2 = ex.execute("write_file", {"path": str(target), "content": "v2"})
    assert ev2.ok and target.read_text(encoding="utf-8") == "v2"


# ── full runtime lifecycle: chat create -> chat update stays instant ──────

def _build(tmp_path, plan):
    sys.path.insert(0, str(ROOT / "tests"))
    from test_runtime import build  # noqa: PLC0415 — shared fixture builder
    return build(tmp_path, plan)


def test_chat_created_file_is_recognized_on_second_write(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    target = docs / "diary.txt"
    plan = {"steps": [{"verb": "write_file",
                       "args": {"path": str(target), "content": "day one"},
                       "why": "লিখো"}]}
    rt, _ = _build(tmp_path, plan)
    out1 = asyncio.run(rt.handle_command("ডায়েরি লিখো"))
    assert not out1.get("approvals")                          # create = instant
    assert target.read_text(encoding="utf-8") == "day one"
    # THE v13.25.10-missed integration: the ledger row (real AuditLog JSON)
    # makes the second write of the SAME path instant too — no park, no card.
    out2 = asyncio.run(rt.handle_command("ডায়েরি আবার লিখো"))
    assert not out2.get("approvals")
    assert target.read_text(encoding="utf-8") == "day one"
    assert normalize_written_path(str(target)) in \
        known_written_paths(rt.store, "write_file")


def test_chat_user_file_still_parks_after_fix(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    target = docs / "mine.txt"
    target.write_text("user's own words", encoding="utf-8")
    rt, _ = _build(tmp_path, {"steps": [{
        "verb": "write_file",
        "args": {"path": str(target), "content": "overwrite"}, "why": "x"}]})
    out = asyncio.run(rt.handle_command("এটা বদলাও"))
    assert out["approvals"] and out["approvals"][0]["verb"] == "write_file"
    assert target.read_text(encoding="utf-8") == "user's own words"   # parked, intact
