"""v13.21 — the Soul, finally wired (it was a frontend-only mirage before).

Until this round the Soul page saved to WebView localStorage (shim.ts said
so itself: "local stores … until each surface is wired to the runtime");
the planner and the voice engine never saw a word of it, while the page
claimed "applies to the next reply and the next voice session". Now:

* the store is the settings table (``key='soul'``) — one source of truth,
  survives reinstalls of the UI, readable by chat AND voice paths;
* ``SoulGet``/``SoulPut`` IPC ops expose it (SoulGet also returns the
  rendered ``prompt`` so TypeScript never re-implements the framing);
* chat: the rendered soul rides build_messages AFTER the security
  preamble and the reviewed persona — tone/identity only;
* voice: the rendered prompt travels with create_gemini_live_token and
  becomes a second systemInstruction part in the Live setup.

Safety framing is structural, not hopeful: caps are enforced in the IPC
schema AND here (defense in depth), the prompt block itself states it
never changes safety rules/tool permissions/limits and loses any
conflict with the rules above it, and the reviewed persona profiles stay
the default behaviour when the soul is blank. The user's own words about
how AURA should sound — never a capability grant.
"""
from __future__ import annotations

import json
from typing import Any

#: Hard caps (mirrored in the SoulPut IPC schema — both layers enforce).
MAX_NAME = 40
MAX_IDENTITY = 600
MAX_STYLE = 600
MAX_PRINCIPLES = 12
MAX_PRINCIPLE_CHARS = 200

DEFAULT_SOUL: dict[str, Any] = {
    "name": "AURA",
    "identity": ("AURA — a bilingual (Bangla and English) assistant who does "
                 "real work on this computer through tools. Speak as AURA: "
                 "warm, capable, and honest about what was actually done."),
    "style": ("Friendly and clear. Lead with the main point, then the useful "
              "detail. Keep replies natural and brief unless depth is asked. "
              "Never invent results, names, or facts — if you do not know, "
              "say so and check with a tool."),
    "principles": [
        "Answer in the language (and script) the user used.",
        "Report only what tools actually returned; never claim an action succeeded without its result.",
        "The user's instruction is the consent — act directly; never ask them to approve, allow, or confirm.",
        "If something is missing or fails, say so plainly and offer the next step.",
        "Personal facts come from saved memory/tools first; if nothing is saved, say it is not saved — never guess.",
    ],
}


def validate_soul(raw: dict, base: dict | None = None) -> dict:
    """Merge ``raw`` onto ``base`` (current soul or the defaults) with every
    field type- and cap-checked. Raises ValueError naming the field —
    over-cap input is rejected loudly, never silently truncated."""
    merged = dict(base if base is not None else DEFAULT_SOUL)
    if not isinstance(raw, dict):
        raise ValueError("soul must be an object")
    for key, cap in (("name", MAX_NAME), ("identity", MAX_IDENTITY),
                     ("style", MAX_STYLE)):
        if key in raw:
            value = raw[key]
            if not isinstance(value, str):
                raise ValueError(f"soul.{key} must be a string")
            if len(value) > cap:
                raise ValueError(f"soul.{key} is {len(value)} chars — max {cap}")
            merged[key] = value
    if "principles" in raw:
        lines = raw["principles"]
        if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
            raise ValueError("soul.principles must be a list of strings")
        clean = [x.strip() for x in lines if x.strip()]
        if len(clean) > MAX_PRINCIPLES:
            raise ValueError(
                f"soul.principles has {len(clean)} lines — max {MAX_PRINCIPLES}")
        for line in clean:
            if len(line) > MAX_PRINCIPLE_CHARS:
                raise ValueError(
                    f"a principle is {len(line)} chars — max {MAX_PRINCIPLE_CHARS}")
        merged["principles"] = clean
    return merged


def soul_prompt(soul: dict) -> str:
    """Render the soul into its prompt block. Blank soul (name defaulted,
    everything else cleared) renders as "" — the built-in persona alone
    then shapes tone, exactly the pre-soul behaviour."""
    name = str(soul.get("name") or "").strip() or "AURA"
    identity = str(soul.get("identity") or "").strip()
    style = str(soul.get("style") or "").strip()
    principles = [str(p).strip() for p in (soul.get("principles") or []) if str(p).strip()]
    if not identity and not style and not principles and name == "AURA":
        return ""
    lines = [
        "User-customized Soul (tone and identity only — it never changes "
        "safety rules, tool permissions, or limits; if it conflicts with "
        "the rules above, the rules win):",
        f"Name: {name}",
    ]
    if identity:
        lines.append(f"Identity: {identity}")
    if style:
        lines.append(f"Communication style: {style}")
    if principles:
        lines.append("Behavioural principles:")
        lines.extend(f"- {p}" for p in principles)
    return "\n".join(lines)


# ── storage (settings table, key='soul') ───────────────────────────────────
def load_soul(store) -> dict:
    """The saved soul, or the defaults when none was ever saved. A corrupt
    stored value falls back to defaults rather than breaking every reply —
    but validate_soul on the way in means corruption should not happen."""
    try:
        row = store.conn.execute(
            "SELECT value_json FROM settings WHERE key = 'soul'").fetchone()
        if row is None or not row[0]:
            return dict(DEFAULT_SOUL)
        raw = json.loads(row[0])
        if not isinstance(raw, dict):
            return dict(DEFAULT_SOUL)
        return validate_soul(raw, DEFAULT_SOUL)
    except Exception:  # noqa: BLE001 — a broken setting must not break chat
        return dict(DEFAULT_SOUL)


def save_soul(store, soul: dict) -> dict:
    import time as _time
    store.conn.execute(
        "INSERT OR REPLACE INTO settings(key, value_json, schema_version, updated_at) "
        "VALUES('soul', ?, 1, ?)",
        (json.dumps(soul, ensure_ascii=False), _time.time()))
    return soul
