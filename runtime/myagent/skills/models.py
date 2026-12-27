"""Skill Engine data model + hard limits (single source of truth).

Limits are deliberately small: this engine runs on an 8 GB HP laptop and
must never become a way to smuggle unbounded content into a prompt.
"""
from __future__ import annotations

from dataclasses import dataclass, field

TYPE_KNOWLEDGE = "knowledge"
TYPE_LEARNED = "learned"
TYPE_EXECUTABLE = "executable"
SKILL_TYPES = (TYPE_KNOWLEDGE, TYPE_LEARNED, TYPE_EXECUTABLE)

# Lifecycle (prompt §7): a skill must never become active merely by being
# imported. DISCOVERED/VALIDATING are transient audit states; stored rows
# rest at INSTALLED / ENABLED / DISABLED / REVOKED / ERROR.
DISCOVERED = "discovered"
VALIDATING = "validating"
PENDING_APPROVAL = "pending_approval"
INSTALLED = "installed"
ENABLED = "enabled"
EXECUTING = "executing"
DISABLED = "disabled"
REVOKED = "revoked"
ERROR = "error"
SKILL_STATUSES = (DISCOVERED, VALIDATING, PENDING_APPROVAL, INSTALLED,
                  ENABLED, EXECUTING, DISABLED, REVOKED, ERROR)

SOURCE_BUILTIN = "builtin"
SOURCE_USER = "user"
SOURCE_IMPORTED = "imported"
SOURCE_LEARNED = "learned"

TRUST_BUILTIN = "builtin"
TRUST_USER_CREATED = "user_created"
TRUST_IMPORTED = "imported"
TRUST_APPROVED = "approved"

# ── package / prompt limits ────────────────────────────────────────────────
MAX_SKILL_MD_BYTES = 256 * 1024          # one SKILL.md
MAX_MANIFEST_BYTES = 64 * 1024           # skill.json
MAX_PACKAGE_FILES = 200
MAX_PACKAGE_BYTES = 20 * 1024 * 1024     # total uncompressed
MAX_FILE_BYTES = 5 * 1024 * 1024         # single file
MAX_BODY_CHARS = 4000                    # SKILL.md body injected to planner
MAX_REF_CHARS = 2000                     # one reference file
MAX_CONTEXT_CHARS = 6000                 # whole injected skill block
MAX_CONFIG_BYTES = 8 * 1024              # skill_config JSON
MAX_NAME_CHARS = 120
MAX_DESCRIPTION_CHARS = 500
MAX_HISTORY_SUMMARY = 500

MATCH_THRESHOLD = 0.30                   # matcher confidence floor


@dataclass
class SkillRecord:
    id: str
    name: str
    description: str = ""
    type: str = TYPE_KNOWLEDGE
    version: str = "1.0.0"
    source: str = SOURCE_USER
    status: str = INSTALLED
    trust_level: str = TRUST_IMPORTED
    manifest_hash: str = ""
    manifest: dict = field(default_factory=dict)      # parsed manifest (JSON-safe)
    package_path: str = ""                            # dir holding SKILL.md / skill.json
    usage_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    last_used: float | None = None
    installed_at: float = 0.0
    updated_at: float = 0.0
    tools: list[str] = field(default_factory=list)    # declared tool verbs
    config: dict = field(default_factory=dict)

    def to_dict(self, *, recent_history: list[dict] | None = None) -> dict:
        out = {
            "id": self.id, "name": self.name, "description": self.description,
            "type": self.type, "version": self.version, "source": self.source,
            "status": self.status, "trust_level": self.trust_level,
            "manifest_hash": self.manifest_hash, "manifest": self.manifest,
            "package_path": self.package_path,
            "usage_count": self.usage_count, "success_count": self.success_count,
            "failure_count": self.failure_count, "last_used": self.last_used,
            "installed_at": self.installed_at, "updated_at": self.updated_at,
            "tools": list(self.tools), "config": dict(self.config),
            "executable_enabled": self.type != TYPE_EXECUTABLE,
        }
        if recent_history is not None:
            out["recent_history"] = recent_history
        return out
