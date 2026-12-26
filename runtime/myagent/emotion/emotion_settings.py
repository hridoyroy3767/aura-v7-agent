"""Emotion settings: the single on/off switch (Settings → Emotion).

Stored in the settings table under 'emotion_prefs' — the UI toggle is the
source of truth and mirrors here through MemoryManage emotion_prefs (no new
IPC op needed). Default ON: the user asked for this system; turning it off
stops all analysis immediately (state snapshots already taken simply age
out in memory; nothing was ever persisted).
"""
from __future__ import annotations

import time
from typing import Any

PREFS_KEY = "emotion_prefs"
DEFAULT_EMOTION_PREFS: dict[str, Any] = {"enabled": True}


def _sanitize(raw: Any) -> dict[str, Any]:
    prefs = dict(DEFAULT_EMOTION_PREFS)
    if isinstance(raw, dict) and isinstance(raw.get("enabled"), bool):
        prefs["enabled"] = raw["enabled"]
    return prefs


def load_emotion_prefs(store: Any) -> dict[str, Any]:
    try:
        row = store.conn.execute(
            "SELECT value_json FROM settings WHERE key = ?", (PREFS_KEY,)).fetchone()
        if row is None or not row[0]:
            return dict(DEFAULT_EMOTION_PREFS)
        import json as _json
        return _sanitize(_json.loads(row[0]))
    except Exception:  # noqa: BLE001 — a broken pref must not break chat
        return dict(DEFAULT_EMOTION_PREFS)


def save_emotion_prefs(store: Any, raw: Any) -> dict[str, Any]:
    import json as _json
    prefs = _sanitize(raw)
    store.conn.execute(
        "INSERT OR REPLACE INTO settings(key, value_json, schema_version, updated_at) "
        "VALUES(?, ?, 1, ?)",
        (PREFS_KEY, _json.dumps(prefs, ensure_ascii=False), time.time()))
    return prefs


def emotion_enabled(store: Any) -> bool:
    return bool(load_emotion_prefs(store).get("enabled", True))
