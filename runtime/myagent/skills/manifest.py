"""Skill package parsing + validation.

Knowledge skills: ``SKILL.md`` with a strict, deliberately tiny YAML
frontmatter subset (``key: value`` lines, inline ``[a, b]`` lists — no
nested maps, no anchors; anything fancier is rejected loudly instead of
being half-parsed). Executable skills: strict ``skill.json`` validation.

Nothing here trusts a skill's self-declared claims: tool names are
cross-checked against the live verb registry by the manager, and the
PolicyEngine re-decides every step at run time regardless.
"""
from __future__ import annotations

import hashlib
import json
import re

from ..errors import AuraError, Code
from .models import MAX_DESCRIPTION_CHARS, MAX_NAME_CHARS

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                       r"(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?$")
VERB_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# Permissions an executable skill may DECLARE. Declaration grants nothing:
# execution is disabled on this build, and the PolicyEngine inlines the
# real decision for every concrete action if that ever changes.
KNOWN_PERMISSIONS = frozenset({
    "filesystem.read", "filesystem.write", "network.client",
    "browser.read", "browser.write", "media.play", "system.info",
    "shell.execute",
})

EXECUTABLE_MANIFEST_KEYS = frozenset({
    "id", "name", "version", "description", "type", "entrypoint",
    "tools", "config_schema", "minimum_runtime_version",
})
EXECUTABLE_TOOL_KEYS = frozenset({
    "name", "description", "input_schema", "output_schema", "permissions",
})


def _err(message: str, code: Code = Code.E_SCHEMA_INVALID) -> AuraError:
    return AuraError(message, code=code)


def valid_semver(value: object) -> bool:
    return isinstance(value, str) and bool(SEMVER_RE.match(value.strip()))


# ── knowledge SKILL.md ─────────────────────────────────────────────────────

def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Strict subset: first line ``---``, ``key: value`` lines, closing ``---``.

    Raises AuraError on anything outside the subset (nested maps, lists on
    following lines, duplicate keys) — loud beats silently wrong.
    """
    if not isinstance(text, str):
        raise _err("SKILL.md must be text")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise _err("SKILL.md must start with a '---' frontmatter line")
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        raise _err("SKILL.md frontmatter is never closed with '---'")
    meta: dict[str, object] = {}
    for raw in lines[1:end]:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if raw[:1] in (" ", "\t"):
            raise _err(f"nested frontmatter is not supported: {raw.strip()!r}")
        if ":" not in line:
            raise _err(f"malformed frontmatter line (want 'key: value'): {line!r}")
        key, _, value = line.partition(":")
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key):
            raise _err(f"invalid frontmatter key: {key!r}")
        if key in meta:
            raise _err(f"duplicate frontmatter key: {key!r}")
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            meta[key] = [v.strip().strip("\"'") for v in inner.split(",")] if inner else []
        else:
            meta[key] = value.strip("\"'")
    body = "\n".join(lines[end + 1:]).strip()
    return meta, body


def _str_list(meta: dict, key: str) -> list[str]:
    value = meta.get(key, [])
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def parse_knowledge_manifest(text: str) -> tuple[dict, str]:
    """Validate SKILL.md content → (manifest dict, body)."""
    meta, body = parse_frontmatter(text)
    name = str(meta.get("name") or "").strip()
    if not SLUG_RE.match(name):
        raise _err(f"skill name must be a slug like 'pdf-processing' (got {name!r})")
    description = str(meta.get("description") or "").strip()
    if not description:
        raise _err("SKILL.md frontmatter needs a description")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise _err(f"description is {len(description)} chars — max {MAX_DESCRIPTION_CHARS}")
    version = str(meta.get("version") or "1.0.0").strip()
    if not valid_semver(version):
        raise _err(f"invalid version (want semver like 1.0.0): {version!r}")
    tools = _str_list(meta, "tools")
    for verb in tools:
        if not VERB_RE.match(verb):
            raise _err(f"invalid tool verb in frontmatter: {verb!r}")
    references = _str_list(meta, "references")
    for ref in references:
        if "/" in ref or "\\" in ref or ref in (".", "..") or not ref:
            raise _err(f"reference must be a plain filename inside the skill folder: {ref!r}")
    _raw_init = str(meta.get("initial_status") or "").strip().lower()
    manifest = {
        "id": name,
        "name": str(meta.get("title") or name).strip()[:MAX_NAME_CHARS],
        "description": description,
        "version": version,
        "license": str(meta.get("license") or "").strip()[:80],
        "category": str(meta.get("category") or "").strip()[:60],
        "keywords": _str_list(meta, "keywords")[:24],
        "tools": tools,
        "references": references,
        "type": "knowledge",
        # A shipped library may land disabled (engine rule: imported things
        # never auto-activate); the user's later choice always wins.
        "initial_status": _raw_init if _raw_init in ("enabled", "disabled") else "",
    }
    if not body:
        raise _err("SKILL.md body is empty — a knowledge skill needs instructions")
    return manifest, body


# ── executable skill.json ──────────────────────────────────────────────────

def validate_executable_manifest(raw: object) -> dict:
    """Strict validation of an executable skill manifest."""
    if not isinstance(raw, dict):
        raise _err("executable skill manifest must be a JSON object")
    unknown = set(raw) - EXECUTABLE_MANIFEST_KEYS
    if unknown:
        raise _err(f"unknown manifest field(s): {sorted(unknown)}")
    sid = str(raw.get("id") or "").strip()
    if not SLUG_RE.match(sid):
        raise _err(f"manifest id must be a slug (got {sid!r})")
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > MAX_NAME_CHARS:
        raise _err("manifest name is required (max 120 chars)")
    description = str(raw.get("description") or "").strip()
    if not description or len(description) > MAX_DESCRIPTION_CHARS:
        raise _err("manifest description is required (max 500 chars)")
    version = str(raw.get("version") or "").strip()
    if not valid_semver(version):
        raise _err(f"invalid version (want semver): {version!r}")
    if str(raw.get("type") or "") != "executable":
        raise _err("manifest type must be 'executable' for skill.json packages")
    entrypoint = str(raw.get("entrypoint") or "").strip()
    if (not entrypoint or "/" in entrypoint or "\\" in entrypoint
            or entrypoint in (".", "..") or ".." in entrypoint.split(".")
            or not entrypoint.endswith(".py")):
        raise _err(f"entrypoint must be a plain .py filename inside the package: {entrypoint!r}")
    min_runtime = str(raw.get("minimum_runtime_version") or "").strip()
    if min_runtime and not valid_semver(min_runtime):
        raise _err(f"invalid minimum_runtime_version: {min_runtime!r}")
    tools_raw = raw.get("tools")
    if not isinstance(tools_raw, list) or not tools_raw:
        raise _err("manifest tools must be a non-empty list")
    tools = []
    seen: set[str] = set()
    for i, tool in enumerate(tools_raw):
        if not isinstance(tool, dict):
            raise _err(f"tools[{i}] must be an object")
        t_unknown = set(tool) - EXECUTABLE_TOOL_KEYS
        if t_unknown:
            raise _err(f"tools[{i}] unknown field(s): {sorted(t_unknown)}")
        tname = str(tool.get("name") or "").strip()
        if not VERB_RE.match(tname):
            raise _err(f"tools[{i}].name is not a valid tool name: {tname!r}")
        if tname in seen:
            raise _err(f"duplicate tool name in manifest: {tname!r}")
        seen.add(tname)
        for schema_key in ("input_schema", "output_schema"):
            if not isinstance(tool.get(schema_key), dict):
                raise _err(f"tools[{i}].{schema_key} must be a JSON object (schema)")
        perms = tool.get("permissions") or []
        if not isinstance(perms, list) or any(p not in KNOWN_PERMISSIONS for p in perms):
            raise _err(f"tools[{i}].permissions must be a list drawn from {sorted(KNOWN_PERMISSIONS)}")
        tools.append({
            "name": tname,
            "description": str(tool.get("description") or "").strip()[:300],
            "input_schema": tool.get("input_schema") or {},
            "output_schema": tool.get("output_schema") or {},
            "permissions": list(perms),
        })
    config_schema = raw.get("config_schema") or {}
    if not isinstance(config_schema, dict):
        raise _err("config_schema must be a JSON object")
    return {
        "id": sid, "name": name, "description": description,
        "version": version, "type": "executable", "entrypoint": entrypoint,
        "tools_declared": tools,
        "config_schema": config_schema,
        "minimum_runtime_version": min_runtime,
    }


# ── digests ────────────────────────────────────────────────────────────────

def package_digest(files: dict[str, bytes]) -> str:
    """SHA-256 over the sorted (relpath, content) pairs of a package."""
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(files[rel])
        h.update(b"\0")
    return h.hexdigest()


def manifest_hash(manifest: dict) -> str:
    blob = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
