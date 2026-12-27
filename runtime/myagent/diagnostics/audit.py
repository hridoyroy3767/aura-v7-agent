"""P1 — the action audit ledger.

Every executed step (allowed or approved, successful or failed) becomes one row in
the ``actions`` table. Two properties this module exists to guarantee:

* **args are digested, never stored** — a row carries ``sha256`` of the canonical
  argument JSON, so the ledger can prove "same payload" without retaining file
  contents, message bodies, or anything else a caller passed;
* **failures are recorded too** — an audit that only shows successes teaches the
  wrong lesson; a refused or crashed step gets a ``FAILED`` row with its code.
"""
from __future__ import annotations

import ast
import datetime
import hashlib
import json
import pathlib
import sqlite3
import time
from typing import Any


# ── v13.25.11: ONE serialization contract for actions.result ─────────────
# Root cause of the broken known-file tracking: AuditLog.record stored
# `str(result)` (a Python repr) while known_written_paths() read with
# json.loads — every real row failed to parse and the ledger silently
# looked empty. Every writer and reader now goes through these helpers.
RESULT_MAX_CHARS = 500          # historical cap; the *path* survives truncation
LEGACY_MAX_CHARS = 20_000       # literal_eval guard for legacy rows


def _json_default(obj: Any) -> Any:
    """JSON fallback for values json cannot encode natively (Path, dates)."""
    if isinstance(obj, pathlib.PurePath):
        return str(obj)
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    return str(obj)


def validate_action_result(obj: Any) -> bool:
    """Shape gate for a parsed result: a dict (string keys) or a list.
    Tool evidence is always a dict in practice; scalars are not results."""
    if isinstance(obj, dict):
        return all(isinstance(k, str) for k in obj)
    return isinstance(obj, list)


def serialize_action_result(result: Any) -> str:
    """Serialize an action result to the stored JSON text.

    Oversized results (e.g. read_file bodies) collapse to a small marker
    object that still carries the file *path* when present — provenance
    survives, file contents do not enter the ledger (same privacy intent
    as the old 500-char cap, without corrupting the JSON)."""
    try:
        text = json.dumps(result, ensure_ascii=False, default=_json_default)
    except (TypeError, ValueError):
        text = json.dumps({"unserializable": True, "repr": str(result)[:200]},
                          ensure_ascii=False)
    if len(text) > RESULT_MAX_CHARS:
        keep = result.get("path") if isinstance(result, dict) else None
        text = json.dumps({"_truncated": True,
                           "path": keep if isinstance(keep, str) else None},
                          ensure_ascii=False)
    return text


def deserialize_action_result(raw: Any) -> dict | list | None:
    """Parse a stored result back. Valid JSON first; then VALIDATED legacy
    Python-repr rows via ast.literal_eval (never eval) — dict/list shaped
    only. Anything else (corrupt, truncated, scalar) returns None: one bad
    row must never crash a reader or poison provenance."""
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw if validate_action_result(raw) else None
    if not isinstance(raw, str):
        raw = str(raw)
    text = raw.strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if validate_action_result(obj) else None
    except (ValueError, TypeError):
        pass
    if len(text) > LEGACY_MAX_CHARS:
        return None
    try:
        obj = ast.literal_eval(text)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None
    return obj if validate_action_result(obj) else None


def args_digest(args: Any) -> str:
    """Deterministic digest: key order and whitespace must not change the hash."""
    canon = json.dumps(args, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def record(self, *, task_id: str, verb: str, args: Any, risk_class: str,
               verdict: str, result: Any, ms: int, approval_id: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO actions(task_id,verb,args_hash,risk_class,verdict,"
            "approval_id,result,ms,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (task_id, verb, args_digest(args), risk_class, verdict, approval_id,
             serialize_action_result(result), int(ms), time.time()))

    def record_failure(self, *, task_id: str, verb: str, args: Any, risk_class: str,
                       error: dict, ms: int = 0) -> None:
        self.record(task_id=task_id, verb=verb, args=args, risk_class=risk_class,
                    verdict="FAILED",
                    result={"code": error.get("code"), "message": error.get("message", "")},
                    ms=ms)

    def for_task(self, task_id: str) -> list[sqlite3.Row]:
        cur = self.conn.execute(
            "SELECT verb,args_hash,risk_class,verdict,approval_id,result,ms,created_at "
            "FROM actions WHERE task_id=? ORDER BY id", (task_id,))
        return list(cur.fetchall())
