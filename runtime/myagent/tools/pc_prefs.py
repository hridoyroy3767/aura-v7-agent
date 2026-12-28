"""v13.26.15 — Settings → PC control prefs (the runtime store side).

Before this module the PC-control page was a demo: toggles saved to the
frontend's local store and nothing ever read them. The executor now loads
these prefs fresh on every verb call (one tiny SELECT, same pattern as the
memory prefs):
  - ``enabled``            — master PC-control switch: click / type / launch.
  - ``screen_observation`` — screenshots and screen-reading verbs.
  - ``monitor_index``      — which monitor capture grabs (0 = primary).

Overlay toggles (outline / activity pill / click marker) stay frontend-side:
they only steer the transparent overlay window, never the runtime.
"""
from __future__ import annotations

import json
import time
from typing import Any

PC_PREFS_KEY = "pc_prefs"

#: Defaults match the UI's fresh-install state (everything on, primary monitor).
DEFAULT_PC_PREFS = {"enabled": True, "screen_observation": True, "monitor_index": 0}

#: The UI says "0 = primary monitor"; more than 8 desks is not a real case.
MAX_MONITOR_INDEX = 7


def _sanitize_pc_prefs(raw: Any) -> dict:
    prefs = dict(DEFAULT_PC_PREFS)
    if not isinstance(raw, dict):
        return prefs
    if isinstance(raw.get("enabled"), bool):
        prefs["enabled"] = raw["enabled"]
    if isinstance(raw.get("screen_observation"), bool):
        prefs["screen_observation"] = raw["screen_observation"]
    idx = raw.get("monitor_index")
    if isinstance(idx, bool):
        pass  # True/False is not a monitor number
    elif isinstance(idx, (int, float)):
        prefs["monitor_index"] = max(0, min(int(idx), MAX_MONITOR_INDEX))
    return prefs


def load_pc_prefs(store: Any) -> dict:
    """Current PC-control prefs; defaults when unset/corrupt/store-less.

    A broken pref must never break a tool call, so every failure mode —
    including ``store is None`` (unit tests, early boot) — reads as the
    safe default (PC control on, primary monitor), exactly like the UI.
    """
    if store is None:
        return dict(DEFAULT_PC_PREFS)
    try:
        row = store.conn.execute(
            "SELECT value_json FROM settings WHERE key = ?", (PC_PREFS_KEY,)).fetchone()
        if row is None or not row[0]:
            return dict(DEFAULT_PC_PREFS)
        return _sanitize_pc_prefs(json.loads(row[0]))
    except Exception:  # noqa: BLE001 — a broken pref must not break a tool call
        return dict(DEFAULT_PC_PREFS)


def save_pc_prefs(store: Any, raw: Any) -> dict:
    """Persist sanitized prefs (settings table, key 'pc_prefs')."""
    prefs = _sanitize_pc_prefs(raw)
    store.conn.execute(
        "INSERT OR REPLACE INTO settings(key, value_json, schema_version, updated_at) "
        "VALUES(?, ?, 1, ?)",
        (PC_PREFS_KEY, json.dumps(prefs, ensure_ascii=False), time.time()))
    return prefs
