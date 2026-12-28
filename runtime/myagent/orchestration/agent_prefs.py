"""v13.26.16 — Settings → Agent limits prefs (the runtime store side).

Before this module the Agent limits page was a demo: three numbers saved to
the frontend store and read by nobody, while the real limits lived as
hardcoded constants elsewhere (the IPC bridge's ``max_concurrent = 4``
semaphore, Recovery's ``MAX_ATTEMPTS = 2``). The prefs now feed both:

* ``max_concurrent_tasks`` — the Bridge limiter: how many host→runtime
  calls (chat turns, tool invokes) may run at the same time. Read fresh on
  every call, resizable live; the field hard-clamps to 1..8 (UI range).
* ``max_replans`` — per-task budget of retries of failed steps
  (``Runtime._run_with_recovery`` + ``Recovery.allow_retry``). 0 = a failed
  step is never repeated. Clamped 0..6 (UI range).
* ``max_concurrent_subagents`` — stored (and clamped 1..8) for the day a
  delegated sub-agent engine ships. **No sub-agent engine exists in this
  build** — the Settings field is disabled with that stated plainly. The
  value is persisted now so the setting is real the moment delegation lands,
  instead of being silently dropped today.
"""
from __future__ import annotations

import json
import time
from typing import Any

AGENT_PREFS_KEY = "agent_prefs"

#: Defaults match the UI's fresh-install state (and the legacy constants:
#: concurrent calls were capped at 4 by the bridge, retries at 1 — the UI
#: has shown 3 / 2 since the Stonic-era page; the prefs now make the shown
#: numbers the true ones).
DEFAULT_AGENT_PREFS = {
    "max_concurrent_tasks": 3,
    "max_concurrent_subagents": 2,
    "max_replans": 2,
}

_LIMITS = {  # key -> (min, max) from the Settings page hints
    "max_concurrent_tasks": (1, 8),
    "max_concurrent_subagents": (1, 8),
    "max_replans": (0, 6),
}


def _clamp(key: str, value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    lo, hi = _LIMITS[key]
    return max(lo, min(hi, int(value)))


def _sanitize_agent_prefs(raw: Any) -> dict:
    prefs = dict(DEFAULT_AGENT_PREFS)
    if not isinstance(raw, dict):
        return prefs
    for key in _LIMITS:
        clamped = _clamp(key, raw.get(key))
        if clamped is not None:
            prefs[key] = clamped
    return prefs


def load_agent_prefs(store: Any) -> dict:
    """Current agent-limit prefs; defaults when unset/corrupt/store-less.

    A broken pref must never break a tool call, so every failure mode —
    including ``store is None`` (unit tests, early boot) — reads as the
    defaults, exactly like the UI shows.
    """
    if store is None:
        return dict(DEFAULT_AGENT_PREFS)
    try:
        row = store.conn.execute(
            "SELECT value_json FROM settings WHERE key = ?", (AGENT_PREFS_KEY,)).fetchone()
        if row is None or not row[0]:
            return dict(DEFAULT_AGENT_PREFS)
        return _sanitize_agent_prefs(json.loads(row[0]))
    except Exception:  # noqa: BLE001 — a broken pref must not break a tool call
        return dict(DEFAULT_AGENT_PREFS)


def save_agent_prefs(store: Any, raw: Any) -> dict:
    """Persist sanitized prefs (settings table, key 'agent_prefs')."""
    prefs = _sanitize_agent_prefs(raw)
    store.conn.execute(
        "INSERT OR REPLACE INTO settings(key, value_json, schema_version, updated_at) "
        "VALUES(?, ?, 1, ?)",
        (AGENT_PREFS_KEY, json.dumps(prefs, ensure_ascii=False), time.time()))
    return prefs
