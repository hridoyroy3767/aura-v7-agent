"""v13.26.43 — close-button zombie, round two (HP field logs 2026-12-30).

Field evidence: after closing AURA's window, relaunching from the
desktop icon did NOTHING (no window, no dialog) for 84 minutes while
sidecar sessions kept respawning under a windowless host process
(session-2026-12-30_231940.log: pipe listening 23:19:49, next IPC
00:43:47). Root cause: the v13.26.41 first cut kept the app alive when
an overlay was visible, and focus_existing treated a raised OVERLAY as
success — a transparent overlay silently ate every relaunch.

Contract now: closing the main window destroys the overlays too and
the app exits naturally (no tray exists, so close == quit); a second
launch counts as focused ONLY when the actual main window (title
"AURA", any visibility) was raised; otherwise the dialog says the
actionable thing (Task Manager -> End task).

Sandbox honesty: Rust FFI cannot execute here — source pins; the MSVC
CI build compiles them and the HP close/relaunch cycle proves behavior.
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_main_destroyed_closes_overlays_for_natural_quit():
    rs = _read("apps/desktop/src-tauri/src/lib.rs")
    handler = rs[rs.index("WindowEvent::Destroyed"):]
    handler = handler[:1200]
    assert 'for label in ["pc-overlay", "companion-overlay"]' in handler
    assert "win.close()" in handler
    # the .41 visible-overlay exemption (and its app.exit race) is gone
    assert "overlay_visible" not in rs


def test_focus_only_counts_the_main_window():
    rs = _read("apps/desktop/src-tauri/src/lib.rs")
    enum_fn = rs[rs.index("extern \"system\" fn enum_same_exe"):]
    enum_fn = enum_fn[:1600]
    assert "if title == aura" in enum_fn
    # the old overlay-scoring branches are gone
    assert "visible && !title.is_empty()" not in rs


def test_already_running_dialog_is_actionable():
    rs = _read("apps/desktop/src-tauri/src/lib.rs")
    assert "Open Task Manager, end the AURA task there" in rs
