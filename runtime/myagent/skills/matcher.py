"""Skill matching: deterministic scoring over metadata only.

Progressive disclosure step 1: the matcher sees name/description/keywords/
declared-tools/category — never skill bodies. Bodies load only for the
winner (knowledge.py). No embeddings, no new model: token overlap over
Unicode-normalized text (Bangla tokenizes too, same rule as recipes.py),
plus a small proven-success boost so a skill that keeps working ranks
above one that merely talks alike.
"""
from __future__ import annotations

from ..orchestration.recipes import goal_tokens
from .models import ENABLED, MATCH_THRESHOLD, TYPE_EXECUTABLE


def _skill_texts(record: dict) -> tuple[set[str], set[str], set[str]]:
    manifest = record.get("manifest") or {}
    name_toks = set(goal_tokens(record.get("name", "")))
    kw_toks = set()
    for kw in manifest.get("keywords") or []:
        kw_toks |= set(goal_tokens(kw))
    desc_toks = set(goal_tokens(record.get("description", "")))
    return name_toks, kw_toks, desc_toks


def score_goal(goal: str, record: dict) -> float:
    """0.0–~1.2 confidence that this skill fits this goal. Pure function."""
    goal_toks = set(goal_tokens(goal))
    if not goal_toks:
        return 0.0
    name_toks, kw_toks, desc_toks = _skill_texts(record)
    manifest = record.get("manifest") or {}
    score = 0.0
    # Strongest signals first: the skill's own name/keywords in the goal.
    hits = len(goal_toks & (name_toks | kw_toks))
    score += min(hits * 0.35, 0.7)
    # Description overlap (Jaccard, weight 0.5).
    if desc_toks:
        union = goal_toks | desc_toks
        score += 0.5 * (len(goal_toks & desc_toks) / len(union)) if union else 0.0
    # A declared tool named in the goal (verb or its spaced form).
    lowered = f" {str(goal or '').lower()} "
    for tool in record.get("tools") or []:
        verb = tool["tool_name"] if isinstance(tool, dict) else str(tool)
        if verb in lowered or verb.replace("_", " ") in lowered:
            score += 0.3
            break
    # Category word present.
    category = str(manifest.get("category") or "")
    if category and set(goal_tokens(category)) & goal_toks:
        score += 0.15
    # Proven track record, capped small so it never drowns relevance.
    score += min(int(record.get("success_count") or 0), 20) * 0.005
    score += min(int(record.get("usage_count") or 0), 50) * 0.002
    return score


def rank_matches(goal: str, records: list[dict],
                 threshold: float = MATCH_THRESHOLD) -> list[tuple[dict, float]]:
    """Enabled knowledge/learned skills at/above threshold, best first."""
    scored = []
    for rec in records:
        if rec.get("status") != ENABLED:
            continue
        if rec.get("type") == TYPE_EXECUTABLE:
            continue  # execution disabled on this build — never matched
        s = score_goal(goal, rec)
        if s >= threshold:
            scored.append((rec, round(s, 4)))
    scored.sort(key=lambda pair: (-pair[1], pair[0].get("name", "")))
    return scored
