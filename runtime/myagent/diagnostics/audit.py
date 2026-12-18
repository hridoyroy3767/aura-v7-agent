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

import hashlib
import json
import sqlite3
import time
from typing import Any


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
             str(result)[:500], int(ms), time.time()))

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
