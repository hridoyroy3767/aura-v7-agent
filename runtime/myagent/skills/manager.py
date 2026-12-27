"""SkillManager — discovery, validation, lifecycle, matching context.

Lifecycle rule (hard): importing registers a skill as INSTALLED, never
ENABLED. Only an explicit enable (or an approved learned draft, or a
shipped reviewed builtin) makes the matcher able to see it. Executable
skills can be imported/validated/enabled as records, but execution is
disabled on this build — a subprocess is not a sandbox, and pretending
otherwise would be a security lie (prompt §11E).
"""
from __future__ import annotations

import json
import logging
import pathlib
import shutil

from ..errors import AuraError, Code
from . import knowledge, learned, matcher, security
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
    "Executable skills are disabled on this build: a separate process is "
    "not a security sandbox, and OS-level isolation is not yet verified. "
    "The package was validated and stored, but no skill code has run.")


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
    def ensure_builtins(self) -> int:
        """Register shipped knowledge skills. User choices win: an existing
        row keeps its status/config/usage; only manifest+hash refresh."""
        if not self.builtin_root.is_dir():
            return 0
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
                    "status": existing["status"] if existing else ENABLED,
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
            "executable_note": EXECUTABLE_EXECUTION_NOTE,
        }
        return {"skills": [r.to_dict() for r in records], "stats": stats}

    def get_skill(self, skill_id: str) -> dict | None:
        row = self.store.get_skill_row(skill_id)
        if row is None:
            return None
        rec = _record_from_row(row)
        return rec.to_dict(recent_history=self.store.history(skill_id, 5))

    def require(self, skill_id: str) -> dict:
        row = self.store.get_skill_row(skill_id)
        if row is None:
            raise _err(f"unknown skill: {skill_id!r}")
        return row

    # ── import ─────────────────────────────────────────────────────────────
    def import_package(self, path_str: str, *, dry_run: bool = False) -> dict:
        files, _kind = security.read_package(path_str)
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
