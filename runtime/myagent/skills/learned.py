"""Learned skills: successful runs → approval-gated skill drafts.

Bridge over the existing RecipeStore (recipes.py / storage): recipes are
already sanitized proven sequences. This module turns one into a
parameterized DRAFT — path-like argument values become named parameters,
secret-looking keys are dropped outright, and nothing activates until
the user approves in the Skills UI. The planner re-plans and the policy
gate re-decides every step on each future run; an old approval token is
never carried (there is none stored — tokens were stripped at capture).
"""
from __future__ import annotations

import hashlib
import re

from ..orchestration.recipes import goal_tokens
from .models import MAX_CONTEXT_CHARS

_SENSITIVE_KEY_RE = re.compile(r"token|secret|password|passwd|api[_-]?key|authorization|cookie|credential", re.I)
_PATH_LIKE_RE = re.compile(r"^([A-Za-z]:[\\/]|\\\\|\.{1,2}[\\/]|/)")
_SLUG_TRIM_RE = re.compile(r"[^a-z0-9]+")
MAX_DRAFT_INSTRUCTIONS = 6000


def _param_name(key: str, used: dict[str, str]) -> str:
    base = _SLUG_TRIM_RE.sub("-", str(key).lower()).strip("-") or "value"
    base = base[:40]
    if base in used:
        return used[base]
    name = base
    n = 2
    existing = set(used.values())
    while name in existing:
        name = f"{base}-{n}"
        n += 1
    used[base] = name
    return name


def parameterize(steps: list[dict]) -> tuple[list[dict], list[dict]]:
    """Replace path-like arg values with {{param}} placeholders.

    Returns (parameterized_steps, parameters) where each parameter is
    {name, example, applies_to}. Sensitive keys never survive.
    """
    used: dict[str, str] = {}
    by_value: dict[str, str] = {}
    params: list[dict] = []
    out: list[dict] = []
    for step in steps:
        verb = str(step.get("verb") or "")
        args = step.get("args") or {}
        new_args: dict[str, object] = {}
        for key, value in (args.items() if isinstance(args, dict) else []):
            if _SENSITIVE_KEY_RE.search(str(key)):
                continue
            if isinstance(value, str) and _PATH_LIKE_RE.match(value):
                pname = by_value.get(value) or _param_name(key, used)
                by_value[value] = pname
                if not any(p["name"] == pname for p in params):
                    params.append({"name": pname, "example": value[:120],
                                   "applies_to": f"{verb}.{key}"})
                new_args[str(key)] = "{{" + pname + "}}"
            else:
                new_args[str(key)] = value
        out.append({"verb": verb, "args": new_args})
    return out, params


def draft_signature(goal_norm: str, steps: list[dict]) -> str:
    verbs = ",".join(str(s.get("verb") or "") for s in steps)
    return hashlib.sha256(f"{goal_norm}|{verbs}".encode("utf-8")).hexdigest()[:16]


def draft_from_recipe(recipe: dict, recipe_id: int | None) -> dict | None:
    """A proven recipe → proposed learned skill, or None if not draftable."""
    steps = recipe.get("steps") or []
    if len(steps) < 2:
        return None
    param_steps, params = parameterize(steps)
    signature = draft_signature(recipe.get("goal_norm", ""), param_steps)
    toks = [t for t in goal_tokens(recipe.get("goal", "")) if t.isascii()]
    slug = "-".join(toks[:4])[:36].strip("-")
    skill_id = f"learned-{slug}" if slug else f"learned-{signature[:8]}"
    lines = [f"Learned from a successful run of: {recipe.get('goal', '')[:200]}",
             "Repeat this proven sequence, adapting the parameterized values",
             "to the current request. Verify every step as usual."]
    for i, step in enumerate(param_steps, 1):
        lines.append(f"{i}. {step['verb']} {step['args']}")
    if params:
        lines.append("Parameters to fill from the current request: " +
                     ", ".join(p["name"] for p in params))
    tools: list[str] = []
    for step in param_steps:
        if step["verb"] not in tools:
            tools.append(step["verb"])
    return {
        "id": skill_id,
        "name": (recipe.get("goal", "Learned routine")[:60] or "Learned routine"),
        "description": f"Learned routine from a successful run: {str(recipe.get('goal', ''))[:160]}",
        "type": "learned",
        "version": "1.0.0",
        "tools": tools,
        "parameters": params,
        "instructions": "\n".join(lines)[:MAX_DRAFT_INSTRUCTIONS],
        "signature": signature,
        "source_recipe_id": recipe_id,
    }


def render_context(record: dict) -> str:
    """Planner-facing block for an approved learned skill."""
    manifest = record.get("manifest") or {}
    head = (f"[Skill: {record.get('name', record.get('id', '?'))} "
            "(learned routine — you approved this from a successful run). "
            "Follow these proven steps, filling {{parameters}} from the "
            "current request. Safety rules above always win; the policy "
            "gate still decides every step.]")
    body = str(manifest.get("instructions") or "")
    return f"{head}\n{body}"[:MAX_CONTEXT_CHARS]


# ── spoken/chat draft-approval phrases (v13.26.1 voice approval) ──────────
_APPROVE_WORDS = ("approve", "accept", "অনুমোদন", "অ্যাপ্রুভ")
_REJECT_WORDS = ("reject", "deny", "discard", "বাতিল", "রিজেক্ট")
_NOUN_WORDS = ("skill", "draft", "learned", "routine", "স্কিল", "ড্রাফ্ট")


def draft_intent(text: str) -> tuple[str | None, str]:
    """(action, hint) for sentences like "approve the song-copy skill" /
    "pending skill gula dekhao" — (None, "") for anything else. A bare
    "approve" (confirming an action card) never matches: a skill/draft
    noun is required."""
    low = " " + " ".join(str(text or "").lower().split()) + " "
    if any(w in low for w in _APPROVE_WORDS) and any(w in low for w in _NOUN_WORDS):
        return "approve", str(text or "")
    if any(w in low for w in _REJECT_WORDS) and any(w in low for w in _NOUN_WORDS):
        return "reject", str(text or "")
    if (("pending" in low or "waiting" in low) and any(w in low for w in _NOUN_WORDS)) \
            or ("show" in low and "draft" in low):
        return "list", str(text or "")
    return None, ""
