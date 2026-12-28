"""P4 foundation — SQLite, WAL, migrations, FTS5, encrypted turns.

Rules taken from the contract's storage table:
* `turns.content` is encrypted at rest (Fernet if `cryptography` is installed, otherwise a
  clearly-marked obfuscation fallback that still never writes plaintext into the row blob)
* no secret is ever written to this database — only CredentialRef handles
* migrations are versioned and applied once, in order
* deleting a memory is soft (deleted_at) and purges its vector row in the same transaction
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import sqlite3
import time
import secrets
from dataclasses import dataclass

log = logging.getLogger(__name__)

try:
    from cryptography.fernet import Fernet  # type: ignore
    _HAVE_FERNET = True
except ImportError:  # pragma: no cover
    _HAVE_FERNET = False

SCHEMA_VERSION = 8

MIGRATIONS: list[str] = [
    # v1 — the tables the contract names, plus the FTS index
    """
    CREATE TABLE IF NOT EXISTS sessions(
      id TEXT PRIMARY KEY, title TEXT, created_at REAL NOT NULL, mood TEXT,
      summary TEXT, token_used INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS turns(
      id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL,
      content BLOB NOT NULL, lang TEXT, confidence REAL, trace_id TEXT,
      created_at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS turns_session ON turns(session_id, created_at);
    CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
      content, content='', tokenize='unicode61 remove_diacritics 2');
    CREATE TABLE IF NOT EXISTS tasks(
      id TEXT PRIMARY KEY, session_id TEXT, state TEXT NOT NULL, plan_json TEXT,
      started_at REAL, ended_at REAL, error_code TEXT);
    CREATE TABLE IF NOT EXISTS actions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, verb TEXT NOT NULL,
      args_hash TEXT NOT NULL, risk_class TEXT, verdict TEXT, approval_id TEXT,
      result TEXT, ms INTEGER, created_at REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS approvals(
      id TEXT PRIMARY KEY, action_hash TEXT NOT NULL, nonce TEXT, expires_at REAL,
      decision TEXT, decided_at REAL);
    CREATE TABLE IF NOT EXISTS memories(
      id TEXT PRIMARY KEY, kind TEXT, text TEXT, source_turn INTEGER,
      created_at REAL, deleted_at REAL);
    CREATE TABLE IF NOT EXISTS traces(
      id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, seq INTEGER, stage TEXT,
      data_json TEXT, ts REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS settings(
      key TEXT PRIMARY KEY, value_json TEXT, schema_version INTEGER, updated_at REAL);
    CREATE TABLE IF NOT EXISTS reminders(
      id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL,
      due_ts REAL NOT NULL, fired INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS recipes(
      id INTEGER PRIMARY KEY AUTOINCREMENT, app_hint TEXT NOT NULL DEFAULT '',
      goal TEXT NOT NULL, goal_norm TEXT NOT NULL, steps_json TEXT NOT NULL,
      success_count INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL,
      last_used REAL NOT NULL);
    """,
    # v2 — old turns lack provenance, so fail closed as untrusted; new turns set an explicit bit.
    "ALTER TABLE turns ADD COLUMN trusted INTEGER NOT NULL DEFAULT 0;",
    # v3 — record how a memory entered the vault and when the user consented to a write/delete.
    "ALTER TABLE memories ADD COLUMN provenance TEXT NOT NULL DEFAULT 'legacy'; "
    "ALTER TABLE memories ADD COLUMN consent_at REAL;",
    # v9 (reference port) — confidence: 1.0 for explicit saves, lower for learned hints.
    "ALTER TABLE memories ADD COLUMN confidence REAL NOT NULL DEFAULT 1.0;",
    # v13.0 — the user's own goal text travels with each task record (Tasks page).
    # Appended last on purpose: migration order is the list order.
    "ALTER TABLE tasks ADD COLUMN goal TEXT;",
    # v13.20 — app-recipe memory table. Also re-states reminders: that table
    # only ever lived in the v1 block above, so databases created before
    # v13.15 never got it; IF NOT EXISTS makes this a safe no-op there.
    "CREATE TABLE IF NOT EXISTS reminders("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL,"
    "due_ts REAL NOT NULL, fired INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);"
    "CREATE TABLE IF NOT EXISTS recipes("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, app_hint TEXT NOT NULL DEFAULT '',"
    "goal TEXT NOT NULL, goal_norm TEXT NOT NULL, steps_json TEXT NOT NULL,"
    "success_count INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL,"
    "last_used REAL NOT NULL);",
    # v13.24 — semantic-search vectors, one row per memory, sealed with the same
    # vault as the text (a leaked DB must not leak readable vectors either).
    "CREATE TABLE IF NOT EXISTS memory_embeddings("
    "memory_id TEXT PRIMARY KEY, model TEXT NOT NULL, dims INTEGER NOT NULL,"
    "embedding BLOB NOT NULL, created_at REAL NOT NULL);"
    "CREATE INDEX IF NOT EXISTS memory_embeddings_model ON memory_embeddings(model);",
    # v13.26 — Dynamic Skill Engine tables (knowledge/learned/executable skills,
    # their declared tools, config, approvals, execution history, learned drafts).
    """
    CREATE TABLE IF NOT EXISTS skills(
      id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
      type TEXT NOT NULL, version TEXT NOT NULL DEFAULT '1.0.0',
      source TEXT NOT NULL, status TEXT NOT NULL, trust_level TEXT NOT NULL,
      manifest_hash TEXT NOT NULL DEFAULT '', manifest_json TEXT NOT NULL DEFAULT '{}',
      package_path TEXT NOT NULL DEFAULT '',
      usage_count INTEGER NOT NULL DEFAULT 0, success_count INTEGER NOT NULL DEFAULT 0,
      failure_count INTEGER NOT NULL DEFAULT 0, last_used REAL,
      installed_at REAL NOT NULL, updated_at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS skills_status ON skills(status);
    CREATE INDEX IF NOT EXISTS skills_type ON skills(type);
    CREATE TABLE IF NOT EXISTS skill_tools(
      skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
      tool_name TEXT NOT NULL, permission_requirements TEXT NOT NULL DEFAULT '[]',
      PRIMARY KEY(skill_id, tool_name));
    CREATE TABLE IF NOT EXISTS skill_config(
      skill_id TEXT PRIMARY KEY REFERENCES skills(id) ON DELETE CASCADE,
      config_json TEXT NOT NULL DEFAULT '{}', updated_at REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS skill_approvals(
      id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
      approved_by TEXT NOT NULL DEFAULT 'user', approved_at REAL NOT NULL,
      approval_scope TEXT NOT NULL DEFAULT '', revoked_at REAL);
    CREATE TABLE IF NOT EXISTS skill_execution_history(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
      task_id TEXT, execution_status TEXT NOT NULL,
      started_at REAL NOT NULL, completed_at REAL,
      result_summary TEXT NOT NULL DEFAULT '', error_summary TEXT NOT NULL DEFAULT '',
      tools_used TEXT NOT NULL DEFAULT '[]');
    CREATE INDEX IF NOT EXISTS skill_history_skill ON skill_execution_history(skill_id, started_at);
    CREATE TABLE IF NOT EXISTS skill_drafts(
      id TEXT PRIMARY KEY, source_recipe_id INTEGER,
      proposed_skill_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
      created_at REAL NOT NULL, approved_at REAL, skill_id TEXT);
    CREATE INDEX IF NOT EXISTS skill_drafts_status ON skill_drafts(status);
    """,
]


def _key() -> bytes:
    """One machine-local key, kept outside the database (DPAPI on Windows)."""
    env = os.environ.get("AURA_DB_KEY")
    if env:
        return env.encode()
    kf = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura")) / "db.key"
    kf.parent.mkdir(parents=True, exist_ok=True)
    if kf.exists():
        return kf.read_bytes()
    key = Fernet.generate_key() if _HAVE_FERNET else os.urandom(32).hex().encode()
    kf.write_bytes(key)
    try:
        kf.chmod(0o600)
    except OSError:
        pass
    return key


class Vault:
    """Encrypt/decrypt one field. Same interface whichever backend is available."""

    def __init__(self, key: bytes | None = None):
        self.key = key or _key()
        self._f = None
        if _HAVE_FERNET:
            try:                              # accept a raw 32-byte key or a Fernet key
                self._f = Fernet(self.key)
            except (ValueError, TypeError):
                import base64
                self._f = Fernet(base64.urlsafe_b64encode(self.key[:32].ljust(32, b'0')))
        self.backend = "fernet" if self._f else "xor-fallback"

    def seal_bytes(self, raw: bytes) -> bytes:
        if self._f:
            return b"F1" + self._f.encrypt(raw)
        k = self.key if isinstance(self.key, bytes) else self.key.encode()
        return b"X1" + bytes(b ^ k[i % len(k)] for i, b in enumerate(raw))

    def open_bytes(self, blob: bytes) -> bytes:
        if blob[:2] == b"F1" and self._f:
            return self._f.decrypt(blob[2:])
        if blob[:2] == b"X1":
            k = self.key if isinstance(self.key, bytes) else self.key.encode()
            return bytes(b ^ k[i % len(k)] for i, b in enumerate(blob[2:]))
        raise ValueError("unknown Vault blob header")

    def seal(self, text: str) -> bytes:
        return self.seal_bytes(text.encode("utf-8"))

    def open(self, blob: bytes) -> str:
        return self.open_bytes(blob).decode("utf-8")


@dataclass
class Store:
    path: pathlib.Path
    vault: Vault | None = None
    conn: sqlite3.Connection | None = None

    def __post_init__(self):
        self.path = pathlib.Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.vault = self.vault or Vault()
        # v13.10: the executor now runs on worker threads (runtime.py — a slow
        # tool must never freeze the IPC loop). CPython's sqlite3 ships the
        # SQLite library in serialized mode and this connection is autocommit
        # (isolation_level=None) with short statements, so sharing it across
        # threads is safe — but the default check_same_thread=True would raise
        # ProgrammingError the moment a worker thread touches it.
        self.conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.migrate()

    # ── migrations ─────────────────────────────────────────────────────────
    def version(self) -> int:
        self.conn.execute("CREATE TABLE IF NOT EXISTS schema_meta(k TEXT PRIMARY KEY, v INTEGER)")
        row = self.conn.execute("SELECT v FROM schema_meta WHERE k='version'").fetchone()
        return int(row["v"]) if row else 0

    def migrate(self) -> int:
        cur = self.version()
        if cur < SCHEMA_VERSION:
            # v13.26.20: an existing database is backed up BEFORE any
            # migration runs, so a bad upgrade can be rolled back by hand
            # from <db>.pre-v<SCHEMA_VERSION>.bak beside the database.
            self._backup_before_migrate()
        for i, script in enumerate(MIGRATIONS[cur:], start=cur + 1):
            with self.conn:                      # one transaction per migration
                self.conn.executescript(script)
                self.conn.execute("INSERT OR REPLACE INTO schema_meta(k, v) VALUES('version', ?)", (i,))
            cur = i
        return cur

    def _backup_before_migrate(self) -> None:
        """Online-backup copy of the current database, taken before the
        first pending migration applies. A fresh database (no user tables
        yet) has nothing to protect and is skipped. A failed backup is
        logged loudly but never blocks startup — the user still gets the
        app, and the log says exactly what did not happen."""
        try:
            tables = [r[0] for r in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' AND name != 'schema_meta'")]
            if not tables:
                return
            dest_path = self.path.with_name(f"{self.path.name}.pre-v{SCHEMA_VERSION}.bak")
            dest = sqlite3.connect(dest_path)
            try:
                self.conn.backup(dest)
            finally:
                dest.close()
            log.info("pre-migration backup written: %s", dest_path)
        except Exception as exc:  # noqa: BLE001 — startup must survive it
            log.warning("pre-migration backup FAILED (%s: %s) — migrating anyway",
                        type(exc).__name__, exc)

    # ── sessions & turns ───────────────────────────────────────────────────
    def create_session(self, title: str = "", mood: str | None = None) -> str:
        sid = f"s_{int(time.time()*1000):x}_{secrets.token_hex(3)}"
        self.conn.execute("INSERT INTO sessions(id,title,created_at,mood) VALUES(?,?,?,?)",
                          (sid, title, time.time(), mood))
        return sid

    def add_turn(self, session_id: str, role: str, content: str, *, lang: str = "bn",
                 confidence: float | None = None, trace_id: str | None = None,
                 trusted: bool = True) -> int:
        blob = self.vault.seal(content)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO turns(session_id,role,content,lang,confidence,trace_id,created_at,trusted) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (session_id, role, blob, lang, confidence, trace_id, time.time(), int(bool(trusted))))
            tid = int(cur.lastrowid)
            self.conn.execute("INSERT INTO turns_fts(rowid, content) VALUES(?,?)", (tid, content))
        return tid

    def turn_text(self, turn_id: int) -> str:
        row = self.conn.execute("SELECT content FROM turns WHERE id=?", (turn_id,)).fetchone()
        return self.vault.open(row["content"]) if row else ""

    def recent_turns(self, session_id: str, *, limit: int = 50,
                     before_turn_id: int | None = None) -> list[dict]:
        """Return decrypted, chronological turns for one session, newest bounded by limit."""
        lim = max(1, min(int(limit), 200))
        if before_turn_id is None:
            rows = self.conn.execute(
                "SELECT id,role,content,lang,trace_id,created_at,trusted FROM turns "
                "WHERE session_id=? ORDER BY id DESC LIMIT ?", (session_id, lim)).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id,role,content,lang,trace_id,created_at,trusted FROM turns "
                "WHERE session_id=? AND id<? ORDER BY id DESC LIMIT ?",
                (session_id, int(before_turn_id), lim)).fetchall()
        return [{"id": int(r["id"]), "role": r["role"], "content": self.vault.open(r["content"]),
                 "lang": r["lang"], "trace_id": r["trace_id"], "created_at": r["created_at"],
                 "trusted": bool(r["trusted"])} for r in reversed(rows)]

    def get_session_summary(self, session_id: str) -> str:
        row = self.conn.execute("SELECT summary FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row or not row["summary"]:
            return ""
        value = row["summary"]
        if isinstance(value, bytes) and value[:2] in (b"F1", b"X1"):
            return self.vault.open(value)
        return str(value)                     # legacy plaintext summaries remain readable

    def set_session_summary(self, session_id: str, summary: str) -> bool:
        cur = self.conn.execute("UPDATE sessions SET summary=? WHERE id=?",
                                (self.vault.seal(summary), session_id))
        return cur.rowcount == 1

    def search(self, query: str, limit: int = 10) -> list[dict]:
        rows = self.conn.execute(
            "SELECT t.id, t.session_id, t.role, t.lang, snippet(turns_fts, 0, '[', ']', '…', 12) AS s "
            "FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid "
            "WHERE turns_fts MATCH ? ORDER BY rank LIMIT ?", (query, limit)).fetchall()
        return [dict(r) for r in rows]

    # ── memories ───────────────────────────────────────────────────────────
    @staticmethod
    def _norm_memory(text: str) -> str:
        return re.sub(r"\s+", " ", (text or "").strip().casefold())

    def add_memory(self, text: str, kind: str = "fact", source_turn: int | None = None, *,
                   provenance: str = "legacy", consent_at: float | None = None,
                   confidence: float = 1.0) -> str:
        # v9 (reference port) — dedupe: the same fact saved twice is ONE memory whose
        # confidence only goes up; the id the user already knows stays stable.
        norm = self._norm_memory(text)
        for row in self.conn.execute(
                "SELECT id,text,confidence FROM memories WHERE deleted_at IS NULL").fetchall():
            if self._norm_memory(self._decode_memory_row(row)["text"]) == norm:
                self.conn.execute(
                    "UPDATE memories SET confidence=MAX(COALESCE(confidence,1.0),?), "
                    "provenance=?, consent_at=? WHERE id=?",
                    (float(confidence), provenance, consent_at, row["id"]))
                return row["id"]
        mid = f"m_{int(time.time()*1000):x}_{secrets.token_hex(3)}"
        self.conn.execute(
            "INSERT INTO memories(id,kind,text,source_turn,created_at,provenance,consent_at,confidence) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (mid, kind, self.vault.seal(text), source_turn, time.time(), provenance, consent_at,
             float(confidence)))
        return mid

    def prune_memories(self, days: int) -> int:
        """Soft-delete memories older than `days` (0 = keep everything)."""
        if days <= 0:
            return 0
        cut = time.time() - days * 86400
        rows = self.conn.execute(
            "SELECT id FROM memories WHERE deleted_at IS NULL AND created_at<?", (cut,)).fetchall()
        for row in rows:
            self.conn.execute("UPDATE memories SET deleted_at=? WHERE id=?", (time.time(), row["id"]))
            self.conn.execute("DELETE FROM memory_embeddings WHERE memory_id=?", (row["id"],))
        return len(rows)

    def _decode_memory_row(self, row) -> dict:
        out = dict(row)
        value = out.get("text")
        if isinstance(value, bytes) and value[:2] in (b"F1", b"X1"):
            out["text"] = self.vault.open(value)
        else:                                # legacy plaintext memory rows
            out["text"] = str(value or "")
        return out

    def get_memory(self, memory_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT id,kind,text,source_turn,created_at,deleted_at,provenance,consent_at,confidence "
            "FROM memories WHERE id=? AND deleted_at IS NULL", (memory_id,)).fetchone()
        return self._decode_memory_row(row) if row else None

    def list_memories(self, *, limit: int = 50) -> list[dict]:
        lim = max(1, min(int(limit), 300))
        rows = self.conn.execute(
            "SELECT id,kind,text,source_turn,created_at,provenance,consent_at,confidence "
            "FROM memories WHERE deleted_at IS NULL ORDER BY created_at DESC,id DESC LIMIT ?", (lim,)).fetchall()
        return [self._decode_memory_row(r) for r in rows]

    def search_memories(self, query: str, *, limit: int = 10) -> list[dict]:
        """Ranked word-overlap search over the bounded decrypted scan (v9, reference port).

        A plaintext FTS index cannot exist next to vault-sealed text — so ranking
        happens while the rows are open: shared words score 2, exact substring 1,
        newest wins ties. Works for non-Latin and Latin alike."""
        needle = (query or "").casefold().strip()
        if not needle:
            return []
        words = [w for w in needle.split() if len(w) > 1]
        lim = max(1, min(int(limit), 50))
        rows = self.conn.execute(
            "SELECT id,kind,text,source_turn,created_at,provenance,consent_at,confidence "
            "FROM memories WHERE deleted_at IS NULL ORDER BY created_at DESC,id DESC LIMIT 1000").fetchall()
        scored = []
        for row in rows:
            item = self._decode_memory_row(row)
            body = item["text"].casefold()
            score = 0
            if needle and needle in body:
                score += 2
            score += sum(1 for w in words if w in body)
            if score > 0:
                scored.append((-score, -float(item.get("created_at") or 0), item))
        scored.sort(key=lambda t: (t[0], t[1]))
        found = []
        for _s, _c, item in scored:
            found.append(item)
            if len(found) >= lim:
                    break
        return found

    def update_memory(self, memory_id: str, text: str, kind: str, *,
                      provenance: str = "legacy", consent_at: float | None = None) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "UPDATE memories SET text=?,kind=?,provenance=?,consent_at=? "
                "WHERE id=? AND deleted_at IS NULL",
                (self.vault.seal(text), kind, provenance, consent_at, memory_id))
        return cur.rowcount == 1

    def forget(self, memory_id: str, *, consent_at: float | None = None) -> bool:
        """Soft-delete here; the caller purges the vector row in the same transaction scope."""
        with self.conn:
            cur = self.conn.execute(
                "UPDATE memories SET deleted_at=?,consent_at=COALESCE(?,consent_at) "
                "WHERE id=? AND deleted_at IS NULL",
                (time.time(), consent_at, memory_id))
            self.conn.execute("DELETE FROM memory_embeddings WHERE memory_id=?", (memory_id,))
        return cur.rowcount == 1

    # ── semantic vectors (v13.24) ──────────────────────────────────────────
    def set_memory_embedding(self, memory_id: str, model: str, values) -> None:
        """Store one memory's vector (float32), sealed like its text."""
        from array import array as _array
        vec = _array("f", [float(v) for v in values])
        blob = self.vault.seal_bytes(vec.tobytes())
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO memory_embeddings(memory_id,model,dims,embedding,created_at) "
                "VALUES(?,?,?,?,?)",
                (memory_id, model, len(vec), blob, time.time()))

    def get_memory_embedding(self, memory_id: str) -> tuple[str, list[float]] | None:
        row = self.conn.execute(
            "SELECT model,embedding FROM memory_embeddings WHERE memory_id=?",
            (memory_id,)).fetchone()
        if row is None:
            return None
        from array import array as _array
        vec = _array("f")
        vec.frombytes(self.vault.open_bytes(bytes(row["embedding"])))
        return str(row["model"]), list(vec)

    def all_memory_embeddings(self, model: str) -> dict[str, list[float]]:
        rows = self.conn.execute(
            "SELECT memory_id,embedding FROM memory_embeddings WHERE model=?",
            (model,)).fetchall()
        from array import array as _array
        out: dict[str, list[float]] = {}
        for row in rows:
            vec = _array("f")
            vec.frombytes(self.vault.open_bytes(bytes(row["embedding"])))
            out[str(row["memory_id"])] = list(vec)
        return out

    def count_memories(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM memories WHERE deleted_at IS NULL").fetchone()
        return int(row["n"])

    def delete_memory_embedding(self, memory_id: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM memory_embeddings WHERE memory_id=?", (memory_id,))

    def count_memory_embeddings(self, model: str | None = None) -> int:
        if model is None:
            row = self.conn.execute("SELECT COUNT(*) AS n FROM memory_embeddings").fetchone()
        else:
            row = self.conn.execute(
                "SELECT COUNT(*) AS n FROM memory_embeddings WHERE model=?", (model,)).fetchone()
        return int(row["n"])

    # ── task records (v13.0) ─────────────────────────────────────────────────
    def save_task(self, task_id: str, *, session_id: str, goal: str, state: str,
                  error_code: str | None = None, ended: bool = False) -> None:
        """Insert-or-update one task record. The goal is the user's own words."""
        now = time.time()
        row = self.conn.execute("SELECT id FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO tasks(id,session_id,state,started_at,ended_at,error_code,goal)"
                " VALUES(?,?,?,?,?,?,?)",
                (task_id, session_id, state, now, now if ended else None, error_code, goal[:500]))
        else:
            self.conn.execute(
                "UPDATE tasks SET state=?, error_code=?, ended_at=COALESCE(ended_at, ?) WHERE id=?",
                (state, error_code, now if ended else None, task_id))

    def list_tasks(self, limit: int = 20) -> list[dict]:
        """The most recent task records, newest first, with their executed-action counts."""
        rows = self.conn.execute(
            "SELECT id, session_id, state, started_at, ended_at, error_code, goal FROM tasks "
            "ORDER BY started_at DESC LIMIT ?", (int(limit),)).fetchall()
        out = []
        for r in rows:
            counts = self.conn.execute(
                "SELECT COUNT(*) AS n, SUM(CASE WHEN verdict='ALLOW' THEN 1 ELSE 0 END) AS ok_n "
                "FROM actions WHERE task_id=?", (r["id"],)).fetchone()
            out.append({"id": r["id"], "session_id": r["session_id"], "state": r["state"],
                        "goal": r["goal"] or "", "started_at": r["started_at"],
                        "ended_at": r["ended_at"], "error_code": r["error_code"],
                        "actions": int(counts["n"] or 0), "actions_ok": int(counts["ok_n"] or 0)})
        return out

    def task_detail(self, task_id: str) -> dict | None:
        """One task: the record, its executed actions, and its trace events."""
        r = self.conn.execute(
            "SELECT id, session_id, state, started_at, ended_at, error_code, goal FROM tasks "
            "WHERE id=?", (task_id,)).fetchone()
        if r is None:
            return None
        acts = self.conn.execute(
            "SELECT id, verb, risk_class, verdict, approval_id, result, ms, created_at "
            "FROM actions WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        steps = [{"id": f"a{a['id']}", "title": a["verb"], "status": "COMPLETED" if a["verdict"] == "ALLOW"
                  else "FAILED", "tool_id": a["verb"], "risk_class": a["risk_class"],
                  "output_summary": str(a["result"] or "")[:300], "ms": a["ms"]}
                 for a in acts]
        events = [{"id": f"t{t['seq']}", "event_type": t["stage"], "seq": t["seq"],
                   "created_at": t["ts"], "data": json.loads(t["data_json"] or "{}")}
                  for t in self.conn.execute(
                      "SELECT seq, stage, data_json, ts FROM traces WHERE task_id=? ORDER BY seq",
                      (task_id,)).fetchall()]
        return {"id": r["id"], "session_id": r["session_id"], "state": r["state"],
                "goal": r["goal"] or "", "started_at": r["started_at"], "ended_at": r["ended_at"],
                "error_code": r["error_code"], "steps": steps, "events": events}

    # ── traces ─────────────────────────────────────────────────────────────
    def trace(self, task_id: str, seq: int, stage: str, data: dict) -> None:
        redacted = _redact(data)
        self.conn.execute("INSERT INTO traces(task_id,seq,stage,data_json,ts) VALUES(?,?,?,?,?)",
                          (task_id, seq, stage, json.dumps(redacted, ensure_ascii=False), time.time()))

    def replay(self, task_id: str) -> list[dict]:
        rows = self.conn.execute("SELECT seq,stage,data_json,ts FROM traces WHERE task_id=? ORDER BY seq",
                                 (task_id,)).fetchall()
        return [{"seq": r["seq"], "stage": r["stage"], "data": json.loads(r["data_json"]), "ts": r["ts"]}
                for r in rows]

    def close(self) -> None:
        if self.conn:
            self.conn.close()


_SECRET_KEYS = {"api_key", "apikey", "token", "password", "authorization", "secret", "cookie"}


def _redact(obj, depth: int = 0):
    """Trace data is for replaying decisions, never for reading secrets back."""
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        return {k: ("[redacted]" if k.lower() in _SECRET_KEYS else _redact(v, depth + 1))
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_redact(v, depth + 1) for v in obj[:50]]
    if isinstance(obj, str) and len(obj) > 4000:
        return obj[:4000] + "…"
    return obj


class ReminderStore:
    """v13.15 — set_reminder's backing store. Autocommit connection (see
    Store), so inserts are durable immediately; due() marks rows fired in the
    same statement batch so a reminder is delivered exactly once."""

    def __init__(self, store):
        self.conn = store.conn

    def add(self, text: str, due_ts: float) -> int:
        import time as _time
        cur = self.conn.execute(
            "INSERT INTO reminders(text, due_ts, fired, created) VALUES (?, ?, 0, ?)",
            (text, float(due_ts), _time.time()))
        return int(cur.lastrowid)

    def due(self, now: float | None = None) -> list[str]:
        import time as _time
        now = _time.time() if now is None else now
        rows = self.conn.execute(
            "SELECT id, text FROM reminders WHERE fired = 0 AND due_ts <= ? ORDER BY due_ts",
            (now,)).fetchall()
        if rows:
            self.conn.execute(
                "UPDATE reminders SET fired = 1 WHERE id IN (%s)"
                % ",".join(str(int(r[0])) for r in rows))
        return [r[1] for r in rows]

    def pending(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM reminders WHERE fired = 0").fetchone()
        return int(row[0]) if row else 0


class RecipeStore:
    """v13.20 — app-recipe memory (orchestration/recipes.py does matching).

    save() upserts on (goal_norm, app_hint): the same job succeeding again
    refreshes the proven steps and bumps success_count instead of piling
    up duplicates. find_match() scans the most recent rows and applies
    the deterministic Jaccard rule — no embeddings, no guessing."""

    def __init__(self, store):
        self.conn = store.conn

    def save(self, app_hint: str, goal: str, goal_norm: str, steps: list) -> int:
        import json as _json
        import time as _time
        now = _time.time()
        blob = _json.dumps(steps, ensure_ascii=False)
        row = self.conn.execute(
            "SELECT id FROM recipes WHERE goal_norm = ? AND app_hint = ?",
            (goal_norm, app_hint)).fetchone()
        if row:
            self.conn.execute(
                "UPDATE recipes SET steps_json = ?, goal = ?, "
                "success_count = success_count + 1, last_used = ? WHERE id = ?",
                (blob, goal, now, int(row[0])))
            return int(row[0])
        cur = self.conn.execute(
            "INSERT INTO recipes(app_hint, goal, goal_norm, steps_json, "
            "success_count, created, last_used) VALUES (?, ?, ?, ?, 1, ?, ?)",
            (app_hint, goal, goal_norm, blob, now, now))
        return int(cur.lastrowid)

    @staticmethod
    def _row(row) -> dict:
        import json as _json
        return {"id": int(row[0]), "app_hint": row[1], "goal": row[2],
                "goal_norm": row[3],
                "steps": _json.loads(row[4] or "[]"),
                "success_count": int(row[5]), "created": float(row[6]),
                "last_used": float(row[7])}

    _COLS = ("id, app_hint, goal, goal_norm, steps_json, success_count, "
             "created, last_used")

    def find_match(self, goal_norm: str) -> dict | None:
        from ..orchestration.recipes import MATCH_THRESHOLD, similarity
        rows = self.conn.execute(
            f"SELECT {self._COLS} FROM recipes ORDER BY last_used DESC LIMIT 50"
        ).fetchall()
        best, best_key = None, None
        for row in rows:
            recipe = self._row(row)
            score = similarity(goal_norm, recipe["goal_norm"])
            if score < MATCH_THRESHOLD:
                continue
            key = (round(score, 4), recipe["success_count"], recipe["last_used"])
            if best_key is None or key > best_key:
                best, best_key = recipe, key
        return best

    def list_recipes(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            f"SELECT {self._COLS} FROM recipes ORDER BY last_used DESC LIMIT ?",
            (int(limit),)).fetchall()
        return [self._row(r) for r in rows]

    def forget(self, app_hint: str | None = None,
               goal_norm: str | None = None) -> int:
        """Delete by app and/or normalized goal. Returns rows deleted.
        Both empty = caller error (the handler guards); here it deletes
        nothing rather than everything."""
        clauses, params = [], []
        if app_hint:
            clauses.append("app_hint = ?")
            params.append(app_hint)
        if goal_norm:
            clauses.append("goal_norm = ?")
            params.append(goal_norm)
        if not clauses:
            return 0
        cur = self.conn.execute(
            "DELETE FROM recipes WHERE " + " OR ".join(clauses), params)
        return int(cur.rowcount or 0)
