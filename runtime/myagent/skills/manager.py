"""SkillManager — discovery, validation, lifecycle, matching context.

Lifecycle rule (hard): importing registers a skill as INSTALLED, never
ENABLED. Only an explicit enable (or an approved learned draft, or a
shipped reviewed builtin) makes the matcher able to see it. Executable
skills run only behind an OFF-by-default engine toggle + a per-digest trust
approval in a separate process — and the code is honest everywhere that a
separate process is NOT a sandbox (prompt §11E).
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

from ..errors import AuraError, Code
from . import knowledge, learned, marketplace, matcher, security
from .manifest import (manifest_hash, package_digest, parse_knowledge_manifest,
                       validate_executable_manifest)
from .models import (DISABLED, ENABLED, INSTALLED, MAX_CONFIG_BYTES,
                     MAX_SKILL_MD_BYTES, SOURCE_BUILTIN, SOURCE_IMPORTED,
                     SOURCE_LEARNED, TRUST_APPROVED, TRUST_BUILTIN,
                     TRUST_IMPORTED, TYPE_EXECUTABLE, TYPE_KNOWLEDGE,
                     TYPE_LEARNED, SkillRecord)
from .store import SkillStore

log = logging.getLogger(__name__)

EXECUTABLE_EXECUTION_NOTE = (
    "Executable skills run ONLY when you trusted the exact package digest "
    "AND turned execution on in the Skills page. The runner is a separate "
    "process with a scrubbed environment — that is NOT a sandbox: while it "
    "runs, skill code has your PC's privileges. Default: OFF.")
EXECUTABLE_TIMEOUT_SECONDS = 30
SKILL_OUTPUT_CAP_BYTES = 131072
# v13.26.38 (audit2 BUG-02): per-stream hard byte limit enforced WHILE the
# process runs — crossing it kills the child. Bounds RAM *and* disk.
SKILL_OUTPUT_HARD_LIMIT_BYTES = 16 * 1024 * 1024


class _SkillOutputLimit(Exception):
    """A skill's stdout/stderr crossed the hard byte limit; child killed."""


# ── v13.26.39 (audit3 BUG-01): kill the whole process TREE, not just the
# direct child. A skill can spawn grandchildren; proc.kill() alone leaves
# them running (CPU/RAM after timeout, overflow, or AURA exit). Windows:
# a Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE — terminating or
# closing the job takes the whole tree, and the OS closes the handle when
# AURA exits, so orphans cannot outlive us. POSIX: own session + killpg.
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


def _make_kill_on_close_job():
    """Windows Job Object handle (int) or None elsewhere/on failure."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTime", ctypes.c_int64),
                ("PerJobUserTime", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint),
                ("SchedulingClass", ctypes.c_uint),
            ]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        ext = _ExtendedLimit()
        ext.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(
            job, 9, ctypes.byref(ext), ctypes.sizeof(ext))  # JobObjectExtendedLimitInformation
        if not ok:
            k32.CloseHandle(job)
            return None
        return job
    except Exception:  # noqa: BLE001 — fall back to plain kill, never block the run
        return None


def _close_job(job) -> None:
    if not job:
        return
    try:
        import ctypes
        ctypes.windll.kernel32.CloseHandle(job)
    except Exception:  # noqa: BLE001
        pass


def _kill_process_tree(proc, job) -> None:
    """Terminate `proc` AND everything it spawned (best-effort)."""
    if job:
        try:
            import ctypes
            ctypes.windll.kernel32.TerminateJobObject(job, 1)
            return
        except Exception:  # noqa: BLE001 — fall through to proc.kill()
            pass
    if os.name == "posix":
        try:
            os.killpg(proc.pid, 9)  # SIGKILL the whole group (child is leader)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001 — already dead is fine
        pass


def _run_capped(cmd: list, body: bytes, *, timeout: float, env: dict,
                cwd: str, cap: int = SKILL_OUTPUT_CAP_BYTES,
                hard_limit: int = SKILL_OUTPUT_HARD_LIMIT_BYTES) -> bytes:
    """Run `cmd` with `body` on stdin; return the last `cap` bytes of stdout.

    v13.26.37 (audit SK-01) moved output to temp files (bounded RAM, but a
    runaway skill could still fill the DISK inside the timeout). v13.26.38
    (audit2 BUG-02) pumps both pipes through counting threads instead:
    only the trailing `cap` bytes are kept in memory, total bytes are
    counted as they stream, and crossing `hard_limit` on either stream
    kills the child and raises _SkillOutputLimit. stdin is fed from its
    own thread so a large payload can never deadlock against output.
    Raises subprocess.TimeoutExpired exactly like subprocess.run did.
    """
    job = _make_kill_on_close_job()
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, env=env, cwd=cwd,
        start_new_session=(os.name == "posix"))
    if job:
        # Assign immediately after spawn (before pumps/feed start; skill
        # code spawns grandchildren well after this). NOTE: do NOT try
        # CREATE_SUSPENDED+ResumeThread here — Popen exposes only the
        # PROCESS handle, and ResumeThread needs the thread handle, so a
        # suspended child would never run (v13.26.39 first attempt, caught
        # by Windows CI: every skill run hung until timeout).
        try:
            import ctypes
            if not ctypes.windll.kernel32.AssignProcessToJobObject(job, proc._handle):
                _close_job(job)
                job = None
        except Exception:  # noqa: BLE001
            _close_job(job)
            job = None
    overflow = threading.Event()
    out_buf = bytearray()
    lock = threading.Lock()

    def _pump(stream, *, keep: bool) -> None:
        total = 0
        # read1: return after ONE raw read (prompt overflow response on
        # Windows pipes; plain read() tries to fill the whole buffer).
        _read = stream.read1 if hasattr(stream, "read1") else stream.read
        try:
            while True:
                chunk = _read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > hard_limit:
                    overflow.set()
                    if proc.poll() is None:
                        _kill_process_tree(proc, job)
                    return
                if keep:
                    with lock:
                        out_buf.extend(chunk)
                        if len(out_buf) > cap:
                            del out_buf[:len(out_buf) - cap]
        except (OSError, ValueError):
            return

    def _feed() -> None:
        try:
            if body:
                proc.stdin.write(body)
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass  # child died first; wait() below surfaces the outcome

    pumps = [
        threading.Thread(target=_pump, args=(proc.stdout,), kwargs={"keep": True},
                         daemon=True, name="skill-stdout-pump"),
        threading.Thread(target=_pump, args=(proc.stderr,), kwargs={"keep": False},
                         daemon=True, name="skill-stderr-pump"),
        threading.Thread(target=_feed, daemon=True, name="skill-stdin-feed"),
    ]
    for t in pumps:
        t.start()
    try:
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc, job)
            proc.wait()
            raise
    finally:
        # Closing the job (KILL_ON_JOB_CLOSE) also reaps anything the child
        # spawned that outlived it — on every exit path.
        _close_job(job)
        for t in pumps:
            t.join(timeout=2)
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except OSError:
            pass
    if overflow.is_set():
        raise _SkillOutputLimit(
            f"skill output exceeded {hard_limit} bytes on stdout/stderr")
    return bytes(out_buf)


def _err(message: str, code: Code = Code.E_SCHEMA_INVALID) -> AuraError:
    return AuraError(message, code=code)


def default_skills_root() -> pathlib.Path:
    import os
    return pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura")) / "skills"


def default_builtin_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "builtin"


def _record_from_row(row: dict) -> SkillRecord:
    tools = []
    for t in row.get("tools") or []:
        tools.append(t["tool_name"] if isinstance(t, dict) else str(t))
    return SkillRecord(
        id=row["id"], name=row.get("name", ""), description=row.get("description", ""),
        type=row.get("type", TYPE_KNOWLEDGE), version=row.get("version", "1.0.0"),
        source=row.get("source", ""), status=row.get("status", ""),
        trust_level=row.get("trust_level", ""), manifest_hash=row.get("manifest_hash", ""),
        manifest=row.get("manifest") or {}, package_path=row.get("package_path", ""),
        usage_count=int(row.get("usage_count") or 0),
        success_count=int(row.get("success_count") or 0),
        failure_count=int(row.get("failure_count") or 0),
        last_used=row.get("last_used"), installed_at=row.get("installed_at") or 0.0,
        updated_at=row.get("updated_at") or 0.0,
        tools=tools, config=row.get("config") or {})


class SkillManager:
    def __init__(self, conn, *, root: pathlib.Path | str | None = None,
                 builtin_root: pathlib.Path | str | None = None,
                 tool_verbs: set[str] | None = None):
        self.store = SkillStore(conn)
        self.root = pathlib.Path(root) if root else default_skills_root()
        self.builtin_root = pathlib.Path(builtin_root) if builtin_root else default_builtin_root()
        self.tool_verbs = set(tool_verbs or ())
        for sub in ("imported", "imported-executable"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    # ── discovery / builtins ───────────────────────────────────────────────
    _BUILTIN_FP_VERSION = "v1"

    def _builtin_fingerprint(self) -> str | None:
        """Cheap stat-only fingerprint of the builtin tree (v13.26.37).

        Hashes directory names + each file's size/mtime — never file
        contents — plus the tool-verb set and the cache version. Two boots
        over an unchanged tree produce the same fingerprint, letting
        ensure_builtins skip re-reading/re-hashing/re-upserting all ~3,300
        shipped skills. Trade-off (accepted): a file edited while
        preserving both size and mtime_ns would be missed until the cache
        version bumps — the full scan still runs whenever anything real
        changed.
        """
        if not self.builtin_root.is_dir():
            return None
        import hashlib
        h = hashlib.sha256()
        h.update(self._BUILTIN_FP_VERSION.encode())
        h.update(b"\0")
        h.update(str(self.builtin_root).encode())
        h.update(b"\0")
        h.update("\0".join(sorted(self.tool_verbs)).encode())
        for child in sorted(p for p in self.builtin_root.iterdir() if p.is_dir()):
            h.update(b"\0")
            h.update(child.name.encode("utf-8", "replace"))
            for path in sorted(child.rglob("*")):
                try:
                    if not path.is_file():
                        continue
                    st = path.stat()
                except OSError:
                    continue
                rel = path.relative_to(child).as_posix()
                h.update(f"|{rel}:{st.st_size}:{st.st_mtime_ns}".encode())
        return h.hexdigest()

    def ensure_builtins(self) -> int:
        """Register shipped knowledge skills. User choices win: an existing
        row keeps its status/config/usage; only manifest+hash refresh."""
        if not self.builtin_root.is_dir():
            return 0
        # v13.26.37 (PERF-01): unchanged tree + rows already present → the
        # full scan would only re-upsert identical rows; skip it.
        fingerprint = self._builtin_fingerprint()
        if fingerprint is not None and \
                self.store.get_meta("builtin_fingerprint") == fingerprint:
            cached = 0
            try:
                row = self.store.conn.execute(
                    "SELECT COUNT(*) FROM skills WHERE source=?",
                    (SOURCE_BUILTIN,)).fetchone()
                cached = int(row[0]) if row else 0
            except Exception:  # noqa: BLE001 — fall through to the full scan
                cached = 0
            if cached:
                log.info("skill engine: %d builtin skill(s) already "
                         "registered (fingerprint cache hit)", cached)
                return cached
        count = 0
        for child in sorted(p for p in self.builtin_root.iterdir() if p.is_dir()):
            md = child / "SKILL.md"
            if not md.is_file():
                continue
            try:
                files = security.scan_folder(child)
                raw = files["SKILL.md"]
                if len(raw) > MAX_SKILL_MD_BYTES:
                    raise _err(f"SKILL.md too large in {child.name}")
                manifest, _body = parse_knowledge_manifest(raw.decode("utf-8"))
                unknown = [t for t in manifest["tools"] if t not in self.tool_verbs]
                if unknown:
                    log.warning("builtin skill %s declares unknown tools %s — skipped",
                                child.name, unknown)
                    continue
                digest = package_digest(files)
                existing = self.store.get_skill_row(manifest["id"])
                rec = {
                    "id": manifest["id"], "name": manifest["name"],
                    "description": manifest["description"], "type": TYPE_KNOWLEDGE,
                    "version": manifest["version"], "source": SOURCE_BUILTIN,
                    "status": existing["status"] if existing else (
                        DISABLED if manifest.get("initial_status") == "disabled"
                        else ENABLED),
                    "trust_level": TRUST_BUILTIN, "manifest_hash": digest,
                    "manifest": manifest, "package_path": str(child),
                    "tools": manifest["tools"],
                }
                if not existing:
                    rec["installed_at"] = 0.0  # store stamps it
                self.store.upsert_skill(rec)
                count += 1
            except Exception as exc:  # noqa: BLE001 — one bad builtin never blocks boot
                log.warning("builtin skill %s skipped: %s", child.name, exc)
        if count:
            log.info("skill engine: %d builtin skill(s) registered", count)
        if fingerprint is not None and count:
            try:
                self.store.set_meta("builtin_fingerprint", fingerprint)
            except Exception:  # noqa: BLE001 — cache is an optimization only
                pass
        return count

    # ── listing / lookup ───────────────────────────────────────────────────
    def list_skills(self) -> dict:
        rows = [self.store.get_skill_row(r["id"]) for r in self.store.list_skill_rows()]
        records = [_record_from_row(r) for r in rows if r]
        stats = {
            "total": len(records),
            "enabled": sum(1 for r in records if r.status == ENABLED),
            "disabled": sum(1 for r in records if r.status == DISABLED),
            "learned": sum(1 for r in records if r.type == TYPE_LEARNED),
            "executable": sum(1 for r in records if r.type == TYPE_EXECUTABLE),
            "pending_drafts": len(self.store.list_drafts(status="pending")),
            "executable_execution_enabled": self.executable_execution_enabled(),
            "executable_note": EXECUTABLE_EXECUTION_NOTE,
        }
        # v13.26.38 (audit2 BUG-04): used skills carry their last 5 execution
        # records so the History tab can show REAL execution history without
        # a detail fetch per skill. Unused skills omit the key entirely
        # (payload stays lean across ~3,300 builtins).
        skills_out = []
        for r in records:
            hist = self.store.history(r.id, 5) if r.usage_count else None
            skills_out.append(r.to_dict(recent_history=hist or None))
        return {"skills": skills_out, "stats": stats}

    def get_skill(self, skill_id: str) -> dict | None:
        row = self.store.get_skill_row(skill_id)
        if row is None:
            return None
        rec = _record_from_row(row)
        out = rec.to_dict(recent_history=self.store.history(skill_id, 5))
        if rec.type == TYPE_EXECUTABLE:
            out["execution"] = self.executable_status(skill_id)
        return out

    def require(self, skill_id: str) -> dict:
        row = self.store.get_skill_row(skill_id)
        if row is None:
            raise _err(f"unknown skill: {skill_id!r}")
        return row

    # ── import ─────────────────────────────────────────────────────────────
    def import_package(self, path_str: str, *, dry_run: bool = False) -> dict:
        files, _kind = security.read_package(path_str)
        return self._import_files(files, dry_run=dry_run)

    def _import_files(self, files: dict, *, dry_run: bool = False) -> dict:
        files = security.unwrap_single_top_folder(files)
        if "SKILL.md" in files:
            return self._import_knowledge(files, dry_run=dry_run)
        if "skill.json" in files:
            return self._import_executable(files, dry_run=dry_run)
        raise _err("package contains neither SKILL.md (knowledge) nor skill.json (executable)")

    def _check_duplicate(self, skill_id: str, digest: str) -> None:
        existing = self.store.get_skill_row(skill_id)
        if existing:
            if existing.get("manifest_hash") == digest:
                raise _err(f"skill {skill_id!r} is already installed (identical package)")
            raise _err(f"a skill with id {skill_id!r} already exists "
                       f"(v{existing.get('version')}) — remove it first or fix the package id")

    def _validate_refs(self, manifest: dict, files: dict[str, bytes]) -> None:
        for ref in manifest.get("references") or []:
            if ref not in files:
                raise _err(f"declared reference is missing from the package: {ref!r}")

    def _import_knowledge(self, files: dict[str, bytes], *, dry_run: bool) -> dict:
        raw = files["SKILL.md"]
        if len(raw) > MAX_SKILL_MD_BYTES:
            raise AuraError("SKILL.md too large", code=Code.E_PAYLOAD_TOO_LARGE)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _err(f"SKILL.md is not valid UTF-8: {exc}") from exc
        manifest, _body = parse_knowledge_manifest(text)
        unknown = [t for t in manifest["tools"] if t not in self.tool_verbs]
        if unknown:
            raise _err(f"knowledge skill declares tools AURA does not have: {unknown}")
        self._validate_refs(manifest, files)
        digest = package_digest(files)
        self._check_duplicate(manifest["id"], digest)
        preview = {"kind": TYPE_KNOWLEDGE, "manifest": manifest,
                   "file_count": len(files), "digest": digest[:12], "warnings": []}
        if dry_run:
            return {"dry_run": True, "preview": preview}
        dest = security.safe_join(self.root, "imported", manifest["id"])
        self._write_files(dest, files)
        self.store.upsert_skill({
            "id": manifest["id"], "name": manifest["name"],
            "description": manifest["description"], "type": TYPE_KNOWLEDGE,
            "version": manifest["version"], "source": SOURCE_IMPORTED,
            "status": INSTALLED, "trust_level": TRUST_IMPORTED,
            "manifest_hash": digest, "manifest": manifest,
            "package_path": str(dest), "tools": manifest["tools"]})
        log.info("skill imported (knowledge): %s", manifest["id"])
        return {"dry_run": False, "preview": preview, "skill": self.get_skill(manifest["id"])}

    def _import_executable(self, files: dict[str, bytes], *, dry_run: bool) -> dict:
        try:
            raw_manifest = json.loads(files["skill.json"].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise _err(f"skill.json is not valid JSON: {exc}") from exc
        manifest = validate_executable_manifest(raw_manifest)
        if manifest["entrypoint"] not in files:
            raise _err(f"declared entrypoint is missing from the package: {manifest['entrypoint']!r}")
        digest = package_digest(files)
        self._check_duplicate(manifest["id"], digest)
        preview = {"kind": TYPE_EXECUTABLE, "manifest": manifest,
                   "file_count": len(files), "digest": digest[:12],
                   "warnings": [EXECUTABLE_EXECUTION_NOTE]}
        if dry_run:
            return {"dry_run": True, "preview": preview}
        dest = security.safe_join(self.root, "imported-executable", manifest["id"])
        self._write_files(dest, files)
        self.store.upsert_skill({
            "id": manifest["id"], "name": manifest["name"],
            "description": manifest["description"], "type": TYPE_EXECUTABLE,
            "version": manifest["version"], "source": SOURCE_IMPORTED,
            "status": INSTALLED, "trust_level": TRUST_IMPORTED,
            "manifest_hash": digest, "manifest": manifest,
            "package_path": str(dest),
            "tools": manifest["tools_declared"]})
        log.info("skill imported (executable, execution disabled): %s", manifest["id"])
        return {"dry_run": False, "preview": preview, "skill": self.get_skill(manifest["id"])}

    @staticmethod
    def _write_files(dest: pathlib.Path, files: dict[str, bytes]) -> None:
        for rel, data in files.items():
            target = security.safe_join(dest, *rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    # ── lifecycle ──────────────────────────────────────────────────────────
    def enable(self, skill_id: str) -> dict:
        row = self.require(skill_id)
        if row.get("status") == "revoked":
            raise _err(f"skill {skill_id!r} was revoked — re-import it to use it again")
        self.store.set_status(skill_id, ENABLED)
        log.info("skill enabled: %s", skill_id)
        return self.get_skill(skill_id)

    def disable(self, skill_id: str) -> dict:
        self.require(skill_id)
        self.store.set_status(skill_id, DISABLED)
        log.info("skill disabled: %s", skill_id)
        return self.get_skill(skill_id)

    def delete(self, skill_id: str) -> dict:
        row = self.require(skill_id)
        if row.get("source") == SOURCE_BUILTIN:
            raise _err("built-in skills cannot be deleted (disable them instead)")
        pkg = row.get("package_path") or ""
        self.store.revoke_approvals(skill_id)
        self.store.delete_skill(skill_id)
        if pkg:
            try:
                target = security.safe_join(self.root, "imported", skill_id)
                alt = security.safe_join(self.root, "imported-executable", skill_id)
                for cand in (target, alt):
                    if str(cand) == str(pathlib.Path(pkg).resolve()) and cand.is_dir():
                        shutil.rmtree(cand, ignore_errors=True)
            except Exception:  # noqa: BLE001 — row is gone; a stale folder is harmless
                pass
        log.info("skill deleted: %s", skill_id)
        return {"deleted": skill_id}

    def configure(self, skill_id: str, config: object) -> dict:
        row = self.require(skill_id)
        if not isinstance(config, dict):
            raise _err("config must be a JSON object")
        blob = json.dumps(config, ensure_ascii=False)
        if len(blob.encode("utf-8")) > MAX_CONFIG_BYTES:
            raise AuraError("skill config too large", code=Code.E_PAYLOAD_TOO_LARGE)
        def _check_keys(d: dict, where: str) -> None:
            for k, v in d.items():
                if learned._SENSITIVE_KEY_RE.search(str(k)):
                    raise _err(f"config key {where}{k!r} looks like a secret — "
                               "skill config never stores secrets")
                if isinstance(v, dict):
                    _check_keys(v, f"{where}{k}.")
        _check_keys(config, "")
        schema = (row.get("manifest") or {}).get("config_schema") or {}
        allowed = set()
        if isinstance(schema, dict):
            props = schema.get("properties")
            if isinstance(props, dict):
                allowed = set(props)
        if allowed:
            extra = set(config) - allowed
            if extra:
                raise _err(f"config key(s) not declared by this skill: {sorted(extra)}")
        merged = {**(row.get("config") or {}), **config}
        self.store.set_config(skill_id, merged)
        return self.get_skill(skill_id)

    def history(self, skill_id: str, limit: int = 20) -> list[dict]:
        self.require(skill_id)
        return self.store.history(skill_id, limit)

    # ── executable execution (v13.26.1 — engine toggle + per-digest trust) ──
    _ENGINE_PREFS_KEY = "skill_engine_prefs"

    def _engine_prefs(self) -> dict:
        try:
            row = self.store.conn.execute(
                "SELECT value_json FROM settings WHERE key=?",
                (self._ENGINE_PREFS_KEY,)).fetchone()
            return json.loads(row[0]) if row and row[0] else {}
        except Exception:  # noqa: BLE001 — preferences must never break listing
            return {}

    def _set_engine_pref(self, key: str, value) -> None:
        prefs = self._engine_prefs()
        prefs[key] = value
        self.store.conn.execute(
            "INSERT INTO settings(key,value_json,schema_version,updated_at) "
            "VALUES(?,?,1,?) ON CONFLICT(key) DO UPDATE SET "
            "value_json=excluded.value_json, updated_at=excluded.updated_at",
            (self._ENGINE_PREFS_KEY, json.dumps(prefs), time.time()))

    def executable_execution_enabled(self) -> bool:
        return self._engine_prefs().get("executable_execution") is True

    def set_executable_execution_enabled(self, enabled: bool) -> dict:
        self._set_engine_pref("executable_execution", bool(enabled))
        log.warning("executable skill execution turned %s by the user",
                    "ON" if enabled else "OFF")
        return {"executable_execution_enabled": bool(enabled)}

    def _current_digest(self, row: dict) -> str:
        files, _ = security.read_package(row.get("package_path") or "")
        files = security.unwrap_single_top_folder(files)
        return package_digest(files)

    def trust_executable(self, skill_id: str) -> dict:
        """User explicitly trusts the EXACT current package bytes. Any later
        file change changes the digest and voids this trust (the gate
        re-checks the digest on every run)."""
        row = self.require(skill_id)
        if row.get("type") != TYPE_EXECUTABLE:
            raise _err(f"skill {skill_id!r} is not an executable skill")
        digest = self._current_digest(row)
        if digest != (row.get("manifest_hash") or ""):
            raise _err("package files changed since import — re-import the "
                       "package before trusting it")
        self.store.add_approval(skill_id, scope=f"execute:{digest[:16]}")
        self.store.set_trust(skill_id, TRUST_APPROVED)
        log.warning("executable skill trusted (digest %s…): %s", digest[:12], skill_id)
        return self.get_skill(skill_id)

    def _executable_gate(self, skill_id: str) -> tuple[dict, str]:
        """(row, current_digest) or raise the first honest refusal."""
        row = self.require(skill_id)
        if row.get("type") != TYPE_EXECUTABLE:
            raise _err(f"skill {skill_id!r} is not an executable skill")
        if row.get("status") != ENABLED:
            raise AuraError(f"skill {skill_id!r} is not enabled "
                            f"(status: {row.get('status')})", code=Code.E_POLICY_DENY)
        if not self.executable_execution_enabled():
            raise AuraError("Executable-skill execution is OFF. Turn it on in "
                            "the Skills page (Skill library → Executable "
                            "execution) — a separate process is not a sandbox.",
                            code=Code.E_POLICY_DENY)
        digest = self._current_digest(row)
        if not self.store.has_active_approval(skill_id, f"execute:{digest[:16]}"):
            raise AuraError("This exact package version is not trusted yet. "
                            "Open the skill in the Skills page and choose "
                            "'Trust this package' — any file change needs a "
                            "fresh trust.", code=Code.E_POLICY_DENY)
        return row, digest

    def executable_status(self, skill_id: str) -> dict:
        row = self.require(skill_id)
        tools = [t.get("name") for t in (row.get("manifest") or {}).get("tools_declared") or []]
        try:
            digest = self._current_digest(row)
            digest_ok = digest == (row.get("manifest_hash") or "")
            trusted = bool(digest_ok and self.store.has_active_approval(
                skill_id, f"execute:{digest[:16]}"))
        except Exception:  # noqa: BLE001 — status is advisory; the gate re-checks
            digest_ok, trusted = False, False
        engine_on = self.executable_execution_enabled()
        reasons = []
        if row.get("status") != ENABLED:
            reasons.append("skill is not enabled")
        if not engine_on:
            reasons.append("engine execution toggle is OFF")
        if not digest_ok:
            reasons.append("package files differ from import (re-import needed)")
        elif not trusted:
            reasons.append("this package digest is not trusted yet")
        return {"ready": bool(trusted and engine_on and row.get("status") == ENABLED),
                "trusted": trusted, "digest_matches": digest_ok,
                "engine_enabled": engine_on, "tools": tools, "reasons": reasons}

    def run_executable(self, skill_id: str, tool: str | None = None,
                       payload: dict | None = None, *,
                       timeout: float = EXECUTABLE_TIMEOUT_SECONDS) -> dict:
        """Run ONE declared tool of a trusted executable skill in a separate
        process (scrubbed environment, timeout kill, capped output). The
        planner/policy path is untouched — this runs only on the user's
        explicit per-skill Run action."""
        row, _digest = self._executable_gate(skill_id)
        manifest = row.get("manifest") or {}
        declared = [t.get("name") for t in manifest.get("tools_declared") or []]
        tool = str(tool or (declared[0] if declared else ""))
        if tool not in declared:
            raise _err(f"skill {skill_id!r} does not declare tool {tool!r} "
                       f"(declared: {declared})")
        if not isinstance(payload, dict):
            payload = {}
        hist = self.begin_execution(skill_id, None)
        env = {k: v for k, v in os.environ.items()
               if k in ("PATH", "SystemRoot", "SYSTEMROOT", "TEMP", "TMP",
                        "LANG", "LC_ALL", "PATHEXT")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        pkg_dir = str(row.get("package_path") or "")
        entrypoint = str(manifest.get("entrypoint") or "")
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--skill-runner", pkg_dir, entrypoint, tool]
        else:
            runner = pathlib.Path(__file__).resolve().parent / "runner.py"
            cmd = [sys.executable, str(runner), pkg_dir, entrypoint, tool]
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            out_tail = _run_capped(cmd, body, timeout=timeout, env=env, cwd=pkg_dir)
            lines = out_tail.decode("utf-8", errors="replace").strip().splitlines()
            reply = json.loads(lines[-1]) if lines else {}
        except subprocess.TimeoutExpired:
            self.finish_execution(hist, skill_id, False,
                                  error_summary=f"tool {tool} timed out after {timeout:g}s",
                                  tools_used=[tool])
            raise AuraError(f"executable skill {skill_id!r} timed out after "
                            f"{timeout:g}s — the process was killed",
                            code=Code.E_TIMEOUT)
        except _SkillOutputLimit as exc:
            self.finish_execution(hist, skill_id, False,
                                  error_summary=f"tool {tool} output limit: {exc}",
                                  tools_used=[tool])
            raise AuraError(f"executable skill {skill_id!r} stopped: {exc}",
                            code=Code.E_TOOL_FAILED)
        except Exception as exc:  # noqa: BLE001
            self.finish_execution(hist, skill_id, False,
                                  error_summary=str(exc)[:200], tools_used=[tool])
            raise _err(f"could not start skill runner: {exc}")
        if reply.get("ok") is True:
            self.finish_execution(hist, skill_id, True,
                                  result_summary=f"{tool} ok", tools_used=[tool])
            return {"skill_id": skill_id, "tool": tool, "ok": True,
                    "result": reply.get("result")}
        err = str(reply.get("error") or "runner returned no result")[:500]
        self.finish_execution(hist, skill_id, False, error_summary=err,
                              tools_used=[tool])
        return {"skill_id": skill_id, "tool": tool, "ok": False, "error": err}

    # ── marketplace (v13.26.1) ─────────────────────────────────────────────
    def marketplace_list(self, url: str) -> dict:
        entries = marketplace.fetch_index(url)
        return {"count": len(entries), "entries": entries}

    def marketplace_install(self, url: str, sha256: str) -> dict:
        data = marketplace.download_package(url, sha256)
        files = security.extract_zip(data)
        return self._import_files(files, dry_run=False)

    # ── library sync export/import (v13.26.1) ──────────────────────────────
    def export_library(self, path_str: str) -> dict:
        """Write packages + records (never secrets — config carries none by
        construction) into a folder. Point it at a Google Drive / Dropbox
        synced folder and the library follows the user between PCs."""
        if not str(path_str or "").strip():
            raise _err("export folder path is required")
        dest = pathlib.Path(str(path_str)).expanduser()
        dest.mkdir(parents=True, exist_ok=True)
        entries, exported = [], []
        for row in self.store.list_skill_rows():
            if row.get("source") == SOURCE_BUILTIN:
                continue
            pkg = row.get("package_path") or ""
            has_pkg = bool(pkg and pathlib.Path(pkg).is_dir())
            if has_pkg:
                target = dest / "packages" / row["id"]
                if target.exists():
                    shutil.rmtree(target, ignore_errors=True)
                shutil.copytree(pkg, target,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            entries.append({
                "id": row["id"], "name": row.get("name", ""),
                "type": row.get("type", ""), "version": row.get("version", ""),
                "source": row.get("source", ""), "trust_level": row.get("trust_level", ""),
                "manifest": row.get("manifest") or {}, "config": row.get("config") or {},
                "tools": [t.get("tool_name") for t in row.get("tools") or []],
                "manifest_hash": row.get("manifest_hash", ""), "has_package": has_pkg})
            exported.append(row["id"])
        (dest / "library.json").write_text(
            json.dumps({"aura_skills_export": 1, "skills": entries},
                       ensure_ascii=False, indent=1), encoding="utf-8")
        log.info("skill library exported: %d skill(s) -> %s", len(exported), dest)
        return {"folder": str(dest), "exported": exported, "count": len(exported)}

    def import_library(self, path_str: str) -> dict:
        """Restore an exported library. Everything lands DISABLED (the same
        rule as every import); identical skills are skipped, not duplicated."""
        src = pathlib.Path(str(path_str or "")).expanduser()
        lib = src / "library.json"
        if not lib.is_file():
            raise _err(f"no library.json in {src} — export a library there first")
        try:
            doc = json.loads(lib.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise _err(f"library.json is not readable JSON: {exc}") from exc
        imported, skipped, errors = [], [], []
        for entry in doc.get("skills") or []:
            sid = str(entry.get("id") or "")
            try:
                existing = self.store.get_skill_row(sid)
                if existing:
                    same = ((existing.get("manifest_hash") or "") == (entry.get("manifest_hash") or "")
                            or (entry.get("has_package") is False
                                and existing.get("type") == entry.get("type")))
                    if same:
                        skipped.append(sid)
                    else:
                        errors.append(f"{sid}: a different skill with this id "
                                      "already exists — remove it first")
                    continue
                if entry.get("has_package"):
                    self.import_package(str(src / "packages" / sid))  # DISABLED, always
                elif entry.get("type") == TYPE_LEARNED:
                    manifest = entry.get("manifest") or {}
                    self.store.upsert_skill({
                        "id": sid, "name": entry.get("name", sid),
                        "description": manifest.get("description", ""),
                        "type": TYPE_LEARNED, "version": entry.get("version", "1.0.0"),
                        "source": SOURCE_LEARNED, "status": INSTALLED,
                        "trust_level": entry.get("trust_level") or TRUST_APPROVED,
                        "manifest_hash": entry.get("manifest_hash") or manifest_hash(manifest),
                        "manifest": manifest, "package_path": "",
                        "tools": entry.get("tools") or manifest.get("tools") or []})
                    if entry.get("config"):
                        self.store.set_config(sid, entry["config"])
                else:
                    errors.append(f"{sid}: export entry has no package and is "
                                  "not a learned skill")
                    continue
                imported.append(sid)
            except Exception as exc:  # noqa: BLE001 — one bad entry must not block the rest
                errors.append(f"{sid}: {exc}")
        log.info("skill library imported: %s (skipped %s, errors %s)",
                 imported, skipped, errors)
        return {"imported": imported, "skipped": skipped, "errors": errors}

    # ── spoken/chat draft approval (v13.26.1) ──────────────────────────────
    def act_on_draft_intent(self, action: str, hint: str = "") -> dict:
        """Resolve approve/reject/list against pending drafts. Ambiguity is
        answered with the option list — never a guess."""
        pending = self.store.list_drafts(status="pending")
        names = [str((d.get("proposed") or {}).get("name") or d["id"]) for d in pending]
        if action == "list":
            if not pending:
                msg = "No learned skill is waiting for your approval."
            else:
                msg = (f"{len(pending)} learned skill(s) waiting for your approval: "
                       + "; ".join(names)
                       + ". Say 'approve the <name> skill', or approve it on the Skills page.")
            return {"action": action, "message": msg, "pending": names}
        if not pending:
            return {"action": action,
                    "message": "No learned skill is waiting for your approval — nothing to do."}
        target = None
        h = (hint or "").strip().lower()
        if h:
            for d in pending:
                p = d.get("proposed") or {}
                if (h and (str(p.get("name", "")).lower() in h
                           or str(p.get("id", "")).lower() in h
                           or d["id"].lower() in h)):
                    target = d
                    break
        if target is None and len(pending) == 1:
            target = pending[0]
        if target is None:
            return {"action": action,
                    "message": "More than one learned skill is pending — tell me which "
                               "one by name: " + "; ".join(names) + "."}
        name = str((target.get("proposed") or {}).get("name") or target["id"])
        if action == "approve":
            skill = self.approve_draft(target["id"])
            return {"action": action, "draft_id": target["id"], "skill": skill,
                    "message": f"Approved — learned skill '{skill.get('name', skill.get('id'))}' is now enabled."}
        if action == "reject":
            self.reject_draft(target["id"])
            return {"action": action, "draft_id": target["id"],
                    "message": f"Rejected — the '{name}' draft is archived and will not run."}
        return {"action": action, "message": "Nothing done."}

    # ── matching / execution context ───────────────────────────────────────
    def match_context(self, goal: str) -> tuple[dict | None, str | None]:
        """Best enabled skill for this goal + its planner context, or (None, None)."""
        rows = self.store.list_skill_rows(status=ENABLED)
        records = [_record_from_row(r) for r in rows
                   if r.get("type") in (TYPE_KNOWLEDGE, TYPE_LEARNED)]
        ranked = matcher.rank_matches(goal, [r.to_dict() for r in records])
        if not ranked:
            return None, None
        best, score = ranked[0]
        log.info("skill matched: %s (score %.2f)", best["id"], score)
        best = {**best, "_score": score}
        return best, self.context_for(best["id"])

    def context_for(self, skill_id: str) -> str:
        row = self.require(skill_id)
        if row.get("status") != ENABLED:
            raise _err(f"skill {skill_id!r} is not enabled (status: {row.get('status')})")
        if row.get("type") == TYPE_EXECUTABLE:
            raise AuraError(EXECUTABLE_EXECUTION_NOTE, code=Code.E_POLICY_DENY)
        rec = _record_from_row(row)
        if rec.type == TYPE_LEARNED:
            return learned.render_context(rec.to_dict())
        return knowledge.render_context(rec.to_dict())

    def begin_execution(self, skill_id: str, task_id: str | None) -> int | None:
        try:
            return self.store.begin_history(skill_id, task_id)
        except Exception:  # noqa: BLE001 — history must never break a run
            return None

    def finish_execution(self, history_id: int | None, skill_id: str | None,
                         ok: bool, result_summary: str = "", error_summary: str = "",
                         tools_used: list[str] | None = None,
                         status: str | None = None, count_usage: bool = True) -> None:
        try:
            if history_id is not None:
                self.store.finish_history(history_id, ok, result_summary,
                                          error_summary, tools_used, status=status)
            if skill_id and count_usage:
                self.store.bump_usage(skill_id, ok)
        except Exception:  # noqa: BLE001
            pass

    # ── learned drafts ─────────────────────────────────────────────────────
    def maybe_draft_from_recipe(self, recipe: dict, recipe_id: int | None) -> dict | None:
        """Success tail hook: propose a draft unless an identical live skill
        or pending draft already exists. Best-effort by contract."""
        proposed = learned.draft_from_recipe(recipe, recipe_id)
        if proposed is None:
            return None
        if self.store.draft_signature_seen(proposed["signature"]):
            return None
        draft_id = f"draft-{proposed['signature']}"
        if self.store.get_draft(draft_id) is not None:
            return None
        self.store.insert_draft(draft_id, recipe_id, proposed)
        log.info("learned skill draft proposed: %s (%s)", draft_id, proposed["id"])
        return {**self.store.get_draft(draft_id)}

    def list_drafts(self, status: str = "pending") -> list[dict]:
        return self.store.list_drafts(status=status)

    def approve_draft(self, draft_id: str) -> dict:
        draft = self.store.get_draft(draft_id)
        if draft is None:
            raise _err(f"unknown draft: {draft_id!r}")
        if draft.get("status") != "pending":
            raise _err(f"draft {draft_id!r} is already {draft.get('status')}")
        proposed = draft.get("proposed") or {}
        signature = proposed.get("signature", "")
        for row in self.store.list_skill_rows(type_=TYPE_LEARNED):
            if (row.get("manifest") or {}).get("signature") == signature:
                self.store.set_draft_status(draft_id, "approved", row["id"])
                return self.get_skill(row["id"])
        skill_id = str(proposed.get("id") or f"learned-{signature[:8]}")
        base, n = skill_id, 2
        while self.store.get_skill_row(skill_id) is not None:
            skill_id = f"{base}-{n}"
            n += 1
        manifest = dict(proposed)
        self.store.upsert_skill({
            "id": skill_id, "name": proposed.get("name", skill_id),
            "description": proposed.get("description", ""), "type": TYPE_LEARNED,
            "version": proposed.get("version", "1.0.0"), "source": SOURCE_LEARNED,
            "status": ENABLED, "trust_level": TRUST_APPROVED,
            "manifest_hash": manifest_hash(manifest), "manifest": manifest,
            "package_path": "", "tools": proposed.get("tools") or []})
        self.store.add_approval(skill_id, scope=f"learned-draft:{draft_id}")
        self.store.set_draft_status(draft_id, "approved", skill_id)
        log.info("learned skill approved: %s (draft %s)", skill_id, draft_id)
        return self.get_skill(skill_id)

    def reject_draft(self, draft_id: str) -> dict:
        if self.store.get_draft(draft_id) is None:
            raise _err(f"unknown draft: {draft_id!r}")
        self.store.set_draft_status(draft_id, "rejected")
        log.info("learned skill draft rejected: %s", draft_id)
        return {"rejected": draft_id}
