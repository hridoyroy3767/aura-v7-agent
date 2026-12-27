"""v13.20 — app-recipe memory (Tier 3 experience memory, UFO2-style).

When a multi-step goal succeeds, the exact verb sequence that worked is
remembered against its goal text. Next time a near-identical request
arrives, the best-matching recipe is handed to the planner as a hint
("this worked before: 1) … 2) …") — the planner reuses or adapts it and
still verifies on screen. Recipes are a memory aid, never a blind replay:
screen state differs run to run, and the policy gate re-decides every
step regardless.

Matching is deliberately boring and deterministic: normalized goal tokens
(lowercased, punctuation-free, Unicode — Bangla goals tokenize too) and
Jaccard similarity ≥ 0.8. "Notepad-এ save করো" vs "Word-এ save করো"
score 3/5 and do NOT match — the app word differing is exactly the case
that must not be guessed at.

Capture rules (enforced in ``extract_recipe``): at least two executed
steps, session/approval token slots stripped, args truncated. Single
loud failures capture nothing.
"""
from __future__ import annotations

import json
import re
from typing import Any

_TOKEN_RE = re.compile(r"[^\W_]+")
_DROP_ARG_KEYS = {"session_token", "approval_token"}
MATCH_THRESHOLD = 0.8
MAX_STORED_STEPS = 12
MAX_GOAL_CHARS = 300
MAX_ARG_CHARS = 200
MAX_HINT_CHARS = 900


def goal_tokens(text: Any) -> list[str]:
    return _TOKEN_RE.findall(str(text or "").lower())


def normalize_goal(text: Any) -> str:
    return " ".join(goal_tokens(text))[:MAX_GOAL_CHARS]


def similarity(a: str, b: str) -> float:
    """Jaccard over the token sets of two NORMALIZED goals ('' → 0.0)."""
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def sanitize_args(args: dict | None) -> dict:
    out: dict[str, Any] = {}
    for key, value in (args or {}).items():
        if key in _DROP_ARG_KEYS:
            continue
        if isinstance(value, str) and len(value) > MAX_ARG_CHARS:
            value = value[:MAX_ARG_CHARS] + "…"
        out[str(key)] = value
    return out


def app_hint_from_steps(steps: list[dict]) -> str:
    """The window/exe the run aimed at, from its first step that named one."""
    for step in steps:
        args = step.get("args") or {}
        for key in ("window", "exe_id", "title"):
            value = str(args.get(key) or "").strip()
            if value:
                return value[:80]
    return ""


def extract_recipe(goal: str, steps: list[dict]) -> dict | None:
    """A successful run → a storable recipe, or None when it must not be
    remembered (too short, empty goal). ``steps`` is the executed
    [{verb, args}] sequence of a COMPLETED task — capture only ever runs
    on the success tail, so a recipe here is a proven sequence."""
    clean_goal = str(goal or "").strip()
    if not clean_goal or len(steps) < 2:
        return None
    kept = [{"verb": str(s.get("verb") or ""),
             "args": sanitize_args(s.get("args") or {})}
            for s in steps[:MAX_STORED_STEPS]]
    kept = [s for s in kept if s["verb"]]
    if len(kept) < 2:
        return None
    return {"app_hint": app_hint_from_steps(kept),
            "goal": clean_goal[:MAX_GOAL_CHARS],
            "goal_norm": normalize_goal(clean_goal),
            "steps": kept}


def format_hint(recipe: dict) -> str:
    """The planner-facing hint text (bounded). Framed as past experience,
    not instruction — it travels inside the untrusted memory wrapper."""
    lines = []
    for i, step in enumerate(recipe.get("steps") or [], 1):
        try:
            args = json.dumps(step.get("args") or {}, ensure_ascii=False)[:160]
        except (TypeError, ValueError):
            args = "{}"
        lines.append(f"{i}. {step.get('verb')} {args}")
    where = f" in {recipe['app_hint']}" if recipe.get("app_hint") else ""
    text = (f"[app-recipe memory] '{recipe.get('goal', '')}' succeeded before{where} "
            f"with this sequence:\n" + "\n".join(lines) +
            "\nIf this request is the same job, reuse the proven sequence "
            "(adjust values to the current screen); verify every step as usual.")
    return text[:MAX_HINT_CHARS]
