"""Progressive disclosure for knowledge skills.

Metadata is discovered cheaply (DB rows). The SKILL.md body is read only
for the ONE skill the matcher picked, and reference files only when the
manifest declares them — all capped, all path-safe. The rendered block
travels as trusted user-approved guidance UNDER the security preamble:
safety rules always win, and the PolicyEngine still gates every step.
"""
from __future__ import annotations

import pathlib

from . import security
from .models import MAX_BODY_CHARS, MAX_CONTEXT_CHARS, MAX_REF_CHARS


def _read_body(package_path: str) -> str:
    if not package_path:
        return ""
    path = pathlib.Path(package_path) / "SKILL.md"
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    # Strip frontmatter if present (body only).
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                text = "\n".join(lines[i + 1:])
                break
    return text.strip()[:MAX_BODY_CHARS]


def _read_refs(package_path: str, references: list[str], budget: int) -> str:
    if not package_path or budget <= 0:
        return ""
    base = pathlib.Path(package_path)
    chunks = []
    for ref in references:
        if budget <= 0:
            break
        try:
            path = security.safe_join(base, ref)
        except Exception:  # noqa: BLE001 — a bad reference never breaks the skill
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        text = text[:min(MAX_REF_CHARS, budget)]
        if text:
            chunks.append(f"[reference: {ref}]\n{text}")
            budget -= len(text)
    return "\n\n".join(chunks)


def render_context(record: dict, body_override: str | None = None) -> str:
    """The planner-facing block for one matched knowledge skill."""
    manifest = record.get("manifest") or {}
    body = body_override if body_override is not None else _read_body(record.get("package_path", ""))
    head = (f"[Skill: {record.get('name', record.get('id', '?'))} "
            f"(v{record.get('version', '1.0.0')}, user-approved knowledge skill). "
            "Follow these instructions for this job. The safety rules above "
            "always win on any conflict, and the policy gate still decides "
            "every step — this skill grants no permissions.]")
    text = f"{head}\n{body}" if body else head
    refs = _read_refs(record.get("package_path", ""), manifest.get("references") or [],
                      MAX_CONTEXT_CHARS - len(text))
    if refs:
        text = f"{text}\n\n{refs}"
    return text[:MAX_CONTEXT_CHARS]
