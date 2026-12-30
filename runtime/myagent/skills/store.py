"""Skill persistence over the existing SQLite store (migration v8).

Plain parameterized SQL on the shared connection — the same discipline as
RecipeStore in storage/db.py. No second database, no ORM.
"""
from __future__ import annotations

import json
import time
import uuid


def _now() -> float:
    return time.time()


class SkillStore:
    def __init__(self, conn):
        self.conn = conn
        # v13.26.37: tiny kv used for the builtin-registration fingerprint
        # cache (see SkillManager.ensure_builtins).
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS skill_meta(k TEXT PRIMARY KEY, v TEXT)")
        self.conn.commit()

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT v FROM skill_meta WHERE k=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO skill_meta(k,v) VALUES(?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))
        self.conn.commit()

    # ── skills ─────────────────────────────────────────────────────────────
    def upsert_skill(self, rec: dict) -> None:
        now = _now()
        rec.setdefault("installed_at", now)
        rec["updated_at"] = now
        self.conn.execute(
            "INSERT INTO skills(id,name,description,type,version,source,status,"
            "trust_level,manifest_hash,manifest_json,package_path,installed_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name,"
            "description=excluded.description,type=excluded.type,version=excluded.version,"
            "source=excluded.source,status=excluded.status,trust_level=excluded.trust_level,"
            "manifest_hash=excluded.manifest_hash,manifest_json=excluded.manifest_json,"
            "package_path=excluded.package_path,updated_at=excluded.updated_at",
            (rec["id"], rec.get("name", ""), rec.get("description", ""), rec["type"],
             rec.get("version", "1.0.0"), rec.get("source", "user"), rec.get("status", "installed"),
             rec.get("trust_level", "imported"), rec.get("manifest_hash", ""),
             json.dumps(rec.get("manifest") or {}, ensure_ascii=False),
             rec.get("package_path", ""), rec["installed_at"], now))
        self.conn.execute("DELETE FROM skill_tools WHERE skill_id=?", (rec["id"],))
        for tool in rec.get("tools") or []:
            if isinstance(tool, dict):
                tname, perms = str(tool.get("name") or ""), tool.get("permissions") or []
            else:
                tname, perms = str(tool), []
            if tname:
                self.conn.execute(
                    "INSERT OR IGNORE INTO skill_tools(skill_id,tool_name,permission_requirements) "
                    "VALUES(?,?,?)", (rec["id"], tname, json.dumps(perms)))

    def get_skill_row(self, skill_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM skills WHERE id=?", (skill_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["manifest"] = json.loads(out.pop("manifest_json") or "{}")
        out["tools"] = [
            {"tool_name": r["tool_name"],
             "permission_requirements": json.loads(r["permission_requirements"] or "[]")}
            for r in self.conn.execute(
                "SELECT tool_name,permission_requirements FROM skill_tools "
                "WHERE skill_id=? ORDER BY tool_name", (skill_id,))
        ]
        cfg = self.conn.execute("SELECT config_json FROM skill_config WHERE skill_id=?",
                                (skill_id,)).fetchone()
        out["config"] = json.loads(cfg["config_json"]) if cfg and cfg["config_json"] else {}
        return out

    def list_skill_rows(self, *, type_: str | None = None,
                        status: str | None = None) -> list[dict]:
        sql = "SELECT id FROM skills WHERE 1=1"
        args: list = []
        if type_:
            sql += " AND type=?"; args.append(type_)
        if status:
            sql += " AND status=?"; args.append(status)
        sql += " ORDER BY name, id"
        return [self.get_skill_row(r["id"]) for r in self.conn.execute(sql, args)]

    def set_status(self, skill_id: str, status: str) -> bool:
        cur = self.conn.execute("UPDATE skills SET status=?, updated_at=? WHERE id=?",
                                (status, _now(), skill_id))
        return cur.rowcount > 0

    def delete_skill(self, skill_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM skills WHERE id=?", (skill_id,))
        ok = cur.rowcount > 0
        if ok:
            self.conn.execute("DELETE FROM skill_config WHERE skill_id=?", (skill_id,))
        return ok

    def set_config(self, skill_id: str, config: dict) -> None:
        self.conn.execute(
            "INSERT INTO skill_config(skill_id,config_json,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(skill_id) DO UPDATE SET config_json=excluded.config_json,"
            "updated_at=excluded.updated_at",
            (skill_id, json.dumps(config, ensure_ascii=False), _now()))

    def add_approval(self, skill_id: str, scope: str = "") -> str:
        aid = "ap_" + uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO skill_approvals(id,skill_id,approved_by,approved_at,approval_scope) "
            "VALUES(?,?, 'user', ?, ?)", (aid, skill_id, _now(), scope[:200]))
        return aid

    def revoke_approvals(self, skill_id: str) -> None:
        self.conn.execute("UPDATE skill_approvals SET revoked_at=? "
                          "WHERE skill_id=? AND revoked_at IS NULL", (_now(), skill_id))

    def has_active_approval(self, skill_id: str, scope_prefix: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM skill_approvals WHERE skill_id=? AND revoked_at IS NULL "
            "AND approval_scope LIKE ? LIMIT 1",
            (skill_id, scope_prefix + "%")).fetchone()
        return row is not None

    def set_trust(self, skill_id: str, trust_level: str) -> None:
        self.conn.execute("UPDATE skills SET trust_level=?, updated_at=? WHERE id=?",
                          (trust_level, _now(), skill_id))

    # ── execution history ──────────────────────────────────────────────────
    def begin_history(self, skill_id: str, task_id: str | None) -> int:
        cur = self.conn.execute(
            "INSERT INTO skill_execution_history(skill_id,task_id,execution_status,"
            "started_at) VALUES(?,?, 'running', ?)", (skill_id, task_id, _now()))
        return int(cur.lastrowid)

    def finish_history(self, history_id: int, ok: bool, result_summary: str = "",
                       error_summary: str = "", tools_used: list[str] | None = None,
                       status: str | None = None) -> None:
        self.conn.execute(
            "UPDATE skill_execution_history SET execution_status=?, completed_at=?, "
            "result_summary=?, error_summary=?, tools_used=? WHERE id=?",
            (status or ("completed" if ok else "failed"), _now(), result_summary[:500],
             error_summary[:500], json.dumps(list(tools_used or [])), history_id))

    def bump_usage(self, skill_id: str, ok: bool) -> None:
        self.conn.execute(
            "UPDATE skills SET usage_count=usage_count+1, "
            "success_count=success_count+?, failure_count=failure_count+?, "
            "last_used=?, updated_at=? WHERE id=?",
            (1 if ok else 0, 0 if ok else 1, _now(), _now(), skill_id))

    def history(self, skill_id: str, limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit or 20), 100))
        rows = self.conn.execute(
            "SELECT * FROM skill_execution_history WHERE skill_id=? "
            "ORDER BY started_at DESC LIMIT ?", (skill_id, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["tools_used"] = json.loads(d.get("tools_used") or "[]")
            except (TypeError, ValueError):
                d["tools_used"] = []
            out.append(d)
        return out

    # ── learned drafts ─────────────────────────────────────────────────────
    def insert_draft(self, draft_id: str, source_recipe_id: int | None,
                     proposed: dict) -> None:
        self.conn.execute(
            "INSERT INTO skill_drafts(id,source_recipe_id,proposed_skill_json,status,created_at) "
            "VALUES(?,?,?, 'pending', ?)",
            (draft_id, source_recipe_id, json.dumps(proposed, ensure_ascii=False), _now()))

    def get_draft(self, draft_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM skill_drafts WHERE id=?", (draft_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["proposed"] = json.loads(out.pop("proposed_skill_json") or "{}")
        return out

    def list_drafts(self, status: str = "pending") -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM skill_drafts WHERE status=? ORDER BY created_at", (status,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["proposed"] = json.loads(d.pop("proposed_skill_json") or "{}")
            out.append(d)
        return out

    def set_draft_status(self, draft_id: str, status: str,
                         skill_id: str | None = None) -> bool:
        cur = self.conn.execute(
            "UPDATE skill_drafts SET status=?, approved_at=?, skill_id=COALESCE(?, skill_id) "
            "WHERE id=? AND status='pending'",
            (status, _now() if status == "approved" else None, skill_id, draft_id))
        return cur.rowcount > 0

    def draft_signature_seen(self, signature: str) -> bool:
        """True when a pending draft OR a live learned skill already carries it."""
        for d in self.list_drafts(status="pending"):
            if (d.get("proposed") or {}).get("signature") == signature:
                return True
        for row in self.list_skill_rows(type_="learned"):
            if (row.get("manifest") or {}).get("signature") == signature:
                return True
        return False
