"""v13.25.10 — permission hardening (P0 §4/§5).

What changed vs v13.25.3's five-verb scope:
- move_file / rename_file / copy_file / zip_folder now park for a human
  Allow/Deny (contract CONFIRM, 9 total) — they can destroy/move user data.
- write_file / edit_spreadsheet confirm CONDITIONALLY in policy.decide:
  creating a new file is instant; overwriting a file AURA has never written
  needs approval; re-writing a file AURA itself wrote before (actions
  ledger) is instant again. The executor re-decides with the same rule, so
  a direct backend call cannot bypass it (executor refuses without token).
- The approval banner payload carries `detail` — one honest line derived
  from the exact pending verb+args. handle_confirm re-derives it and fails
  closed (E_APPROVAL_MISMATCH, nothing runs) if the world changed since
  the banner (target appeared / size changed).

Hardware effects (real Recycle Bin, real apps) are NOT exercised; the file
operations run on tmp_path, which is the part that must never be bypassed.
"""
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code  # noqa: E402
from myagent.policy.policy import PolicyEngine, Verdict  # noqa: E402
from myagent.runtime import _describe_pending  # noqa: E402
from myagent.tools.executor import Executor, known_written_paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FILE_CONFIRM = ("move_file", "rename_file", "copy_file", "zip_folder")


def _docs(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    return docs


def _eng(tmp_path):
    return PolicyEngine(allow_roots=(_docs(tmp_path).resolve(),))


# ── contract shape: exactly 9 CONFIRM ─────────────────────────────────────

def test_contract_confirm_set_is_the_nine(tmp_path):
    schema = json.loads((ROOT / "contracts" / "tools.schema.json").read_text())
    verbs = schema["x-verbs"]
    confirm = {v for v, s in verbs.items() if s.get("requiresApproval")}
    assert confirm == {"trash", "send_message", "submit_form",
                       "empty_recycle_bin", "shutdown_pc", *FILE_CONFIRM}
    for v in FILE_CONFIRM:
        assert verbs[v]["verdict"] == "CONFIRM"
    # conditional verbs stay contract-ALLOW (their confirm is runtime-level)
    assert verbs["write_file"]["verdict"] == "ALLOW"
    assert verbs["edit_spreadsheet"]["verdict"] == "ALLOW"
    assert verbs["run_shell"]["verdict"] == "DENY"


# ── policy: conditional overwrite-confirmation ────────────────────────────

def test_write_file_new_path_is_instant_existing_unknown_confirms(tmp_path):
    eng = _eng(tmp_path)
    docs = _docs(tmp_path)
    new = docs / "fresh.txt"
    d = eng.decide("write_file", {"path": str(new), "content": "x"})
    assert d.verdict is Verdict.ALLOW                      # create = instant
    existing = docs / "mine.txt"
    existing.write_text("precious", encoding="utf-8")
    d = eng.decide("write_file", {"path": str(existing), "content": "overwrite!"})
    assert d.verdict is Verdict.CONFIRM                     # overwrite = ask
    # AURA knows this path (its own earlier write) → instant again:
    known = {"write_file": {os.path.normcase(os.path.abspath(str(existing)))}}  # policy compares normcased keys
    d = eng.decide("write_file", {"path": str(existing), "content": "again"},
                   tool_results=known)
    assert d.verdict is Verdict.ALLOW


def test_write_file_overwrite_with_valid_token_allows_tampered_denies(tmp_path):
    eng = _eng(tmp_path)
    docs = _docs(tmp_path)
    target = docs / "mine.txt"
    target.write_text("v1", encoding="utf-8")
    args = {"path": str(target), "content": "v2"}
    tok = eng.minter.mint("write_file", args, eng.registry["write_file"]["scope"],
                          eng.session)
    assert eng.decide("write_file", args, approval=tok).verdict is Verdict.ALLOW
    tok2 = eng.minter.mint("write_file", args, eng.registry["write_file"]["scope"],
                           eng.session)
    tampered = {"path": str(target), "content": "something-else"}
    d = eng.decide("write_file", tampered, approval=tok2)
    assert d.verdict is Verdict.DENY                        # payload-bound


def test_edit_spreadsheet_existing_confirms_new_allows(tmp_path):
    eng = _eng(tmp_path)
    docs = _docs(tmp_path)
    book = docs / "book.xlsx"
    book.write_bytes(b"pk")
    d = eng.decide("edit_spreadsheet", {"path": str(book), "cells": {"A1": 1}})
    assert d.verdict is Verdict.CONFIRM
    d = eng.decide("edit_spreadsheet",
                   {"path": str(docs / "new.xlsx"), "cells": {"A1": 1}})
    assert d.verdict is Verdict.ALLOW


# ── executor: direct calls cannot bypass the conditional rule ─────────────

class _FakeStore:
    """Minimal actions-ledger stand-in with the real schema columns."""

    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE TABLE actions(id INTEGER PRIMARY KEY, verb TEXT, "
            "verdict TEXT, result TEXT, created_at REAL)")


def test_executor_refuses_unapproved_overwrite_and_allows_known(tmp_path):
    eng = _eng(tmp_path)
    docs = _docs(tmp_path)
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash")
    target = docs / "mine.txt"
    target.write_text("precious", encoding="utf-8")
    # 1. no approval, no prior write → refused before any effect
    try:
        ex.execute("write_file", {"path": str(target), "content": "clobber"})
        raise AssertionError("unapproved overwrite executed")
    except AuraError as exc:
        assert exc.code is Code.E_POLICY_DENY
    assert target.read_text(encoding="utf-8") == "precious"
    # 2. new file → instant, no approval needed
    ev = ex.execute("write_file", {"path": str(docs / "new.txt"), "content": "hi"})
    assert ev.ok and (docs / "new.txt").read_text(encoding="utf-8") == "hi"
    # 3. with a ledger row proving AURA wrote it before → allowed
    store = _FakeStore()
    store.conn.execute(
        "INSERT INTO actions(verb, verdict, result, created_at) VALUES(?,?,?,?)",
        ("write_file", "ALLOW", json.dumps({"path": str(target)}), 1.0))
    ex.tool_results = store
    ev = ex.execute("write_file", {"path": str(target), "content": "v2"})
    assert ev.ok and target.read_text(encoding="utf-8") == "v2"
    # 4. with a valid approval token → allowed even without the ledger row
    ex.tool_results = _FakeStore()
    args = {"path": str(target), "content": "v3"}
    tok = eng.minter.mint("write_file", args, eng.registry["write_file"]["scope"],
                          eng.session)
    ev = ex.execute("write_file", args, approval=tok)
    assert ev.ok and target.read_text(encoding="utf-8") == "v3"


def test_known_written_paths_ignores_garbage_rows(tmp_path):
    store = _FakeStore()
    store.conn.execute(
        "INSERT INTO actions(verb, verdict, result, created_at) VALUES(?,?,?,?)",
        ("write_file", "ALLOW", "not-json", 1.0))
    store.conn.execute(
        "INSERT INTO actions(verb, verdict, result, created_at) VALUES(?,?,?,?)",
        ("write_file", "DENY", json.dumps({"path": "/x/denied.txt"}), 2.0))
    store.conn.execute(
        "INSERT INTO actions(verb, verdict, result, created_at) VALUES(?,?,?,?)",
        ("write_file", "ALLOW", json.dumps({"path": "/x/ok.txt"}), 3.0))
    assert known_written_paths(store, "write_file") == {os.path.normcase(os.path.abspath("/x/ok.txt"))}
    assert known_written_paths(None, "write_file") == set()


# ── banner detail: derived from the exact pending payload ─────────────────

def test_describe_pending_lines(tmp_path):
    docs = _docs(tmp_path)
    existing = docs / "a.txt"
    existing.write_text("12345", encoding="utf-8")
    line = _describe_pending("write_file", {"path": str(existing), "content": "zz"})
    assert line.startswith(f"Overwrite existing file {existing}")
    assert "5 bytes" in line and "not reversible" in line
    line = _describe_pending("write_file",
                             {"path": str(docs / "b.txt"), "content": "héllo"})
    assert line.startswith(f"Create new file {docs / 'b.txt'}")
    out_dir = docs / "sub"
    out_dir.mkdir()
    line = _describe_pending("move_file", {"path": str(existing), "dest": str(out_dir)})
    assert line == f"Move {existing} → {out_dir / 'a.txt'}"
    line = _describe_pending("rename_file",
                             {"path": str(existing), "new_name": "c.txt"})
    assert line == f"Rename {existing} → {docs / 'c.txt'}"
    line = _describe_pending("trash", {"path": str(existing)})
    assert "Move to trash" in line and "Recycle Bin" in line
    line = _describe_pending("send_message", {"channel": "whatsapp", "text": "hi"})
    assert "whatsapp" in line and "hi" in line
    line = _describe_pending("empty_recycle_bin", {})
    assert "permanently" in line
    line = _describe_pending("some_other_verb", {"path": str(existing)})
    assert line.startswith("some_other_verb")


# ── runtime level: park → banner detail → approve/reject/stale ────────────

def _build(tmp_path, plan):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_runtime import build  # noqa: PLC0415 — shared fixture builder
    return build(tmp_path, plan)


def test_chat_overwrite_parks_with_detail_and_approve_executes(tmp_path):
    docs = _docs(tmp_path)
    target = docs / "notes.txt"
    target.write_text("old body", encoding="utf-8")
    rt, _ = _build(tmp_path, {"steps": [{
        "verb": "write_file",
        "args": {"path": str(target), "content": "new body"}, "why": "লিখো"}]})
    out = asyncio.run(rt.handle_command("নোটটা আপডেট করো"))
    assert out["approvals"] and out["approvals"][0]["verb"] == "write_file"
    assert "Overwrite existing file" in out["approvals"][0]["detail"]
    assert target.read_text(encoding="utf-8") == "old body"      # parked
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "completed"
    assert target.read_text(encoding="utf-8") == "new body"


def test_chat_new_file_write_stays_instant(tmp_path):
    docs = _docs(tmp_path)
    target = docs / "fresh.txt"
    rt, _ = _build(tmp_path, {"steps": [{
        "verb": "write_file",
        "args": {"path": str(target), "content": "hello"}, "why": "লিখো"}]})
    out = asyncio.run(rt.handle_command("একটা ফাইল বানাও"))
    assert not out.get("approvals")                              # no friction
    assert target.read_text(encoding="utf-8") == "hello"


def test_stale_approval_fails_closed_when_target_changes(tmp_path):
    docs = _docs(tmp_path)
    target = docs / "notes.txt"
    target.write_text("v1", encoding="utf-8")
    rt, _ = _build(tmp_path, {"steps": [{
        "verb": "write_file",
        "args": {"path": str(target), "content": "agent overwrite"}, "why": "x"}]})
    out = asyncio.run(rt.handle_command("নোটটা বদলাও"))
    aid = out["approvals"][0]["approval_id"]
    # the user edits the file themselves while the banner is up (size changes)
    target.write_text("user edited this meanwhile — much longer", encoding="utf-8")
    res = rt.handle_confirm(aid, "approve")
    assert res["state"] == "failed"
    assert res["error"]["code"] == Code.E_APPROVAL_MISMATCH.value
    # agent's overwrite never ran; the user's newer content survives
    assert target.read_text(encoding="utf-8") == \
        "user edited this meanwhile — much longer"


def test_chat_move_file_parks_and_approve_executes(tmp_path):
    docs = _docs(tmp_path)
    src = docs / "a.txt"
    src.write_text("data", encoding="utf-8")
    dest_dir = docs / "archive"
    dest_dir.mkdir()
    rt, _ = _build(tmp_path, {"steps": [{
        "verb": "move_file",
        "args": {"path": str(src), "dest": str(dest_dir)}, "why": "সরাও"}]})
    out = asyncio.run(rt.handle_command("ফাইলটা সরাও"))
    assert out["approvals"][0]["verb"] == "move_file"
    assert out["approvals"][0]["detail"].startswith("Move ")
    assert src.exists()                                          # parked
    res = rt.handle_confirm(out["approvals"][0]["approval_id"], "approve")
    assert res["state"] == "completed"
    assert not src.exists() and (dest_dir / "a.txt").exists()


def test_voice_overwrite_parks_with_detail_and_never_executes(tmp_path):
    docs = _docs(tmp_path)
    target = docs / "v.txt"
    target.write_text("keep", encoding="utf-8")
    rt, _ = _build(tmp_path, {"steps": []})
    out = asyncio.run(rt.handle_tool_invoke(
        {"verb": "write_file", "args": {"path": str(target), "content": "clobber"}}))
    assert out["ok"] is False and out["pending_approval"] is True
    assert "Overwrite existing file" in out["approvals"][0]["detail"]
    assert target.read_text(encoding="utf-8") == "keep"
    rt.handle_confirm(out["approvals"][0]["approval_id"], "reject")
    assert target.read_text(encoding="utf-8") == "keep"
