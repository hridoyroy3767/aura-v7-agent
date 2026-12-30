"""v13.26.41 HP field fixes, pinned:

1. MUTE — the v13.26.40 Core-card button posted to the bridge path
   ('/voice/mute') straight through the gen-1 shim, which has NO such
   route (404 "No route") — the optimistic toggle silently reverted and
   the mic stayed live. The shim now translates '/v1/agent/mute' →
   bridge '/voice/mute', and the button toasts honestly on failure.
2. SINGLE-INSTANCE ZOMBIE — closing the main window destroyed it while
   hidden overlay windows kept the process (and the mutex) alive with
   no main window anywhere; exact-title FindWindow("AURA") then missed
   the "AURA desktop companion" overlay and every launch dead-ended at
   the dialog. focus_existing is now title-independent (same-executable
   EnumWindows + AttachThreadInput assist), and destroying the main
   window quits the app unless an overlay is genuinely visible.

Sandbox honesty: the Rust FFI cannot execute here — these are source
pins; the MSVC CI build compiles them and the HP run proves behavior.
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_shim_routes_gen1_mute_to_the_bridge():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    assert "p === '/v1/agent/mute'" in shim
    assert "bridgeCall('POST', '/voice/mute'" in shim


def test_mute_button_posts_gen1_route_and_toasts_on_failure():
    dash = _read("apps/desktop/src/gen1/components/dashboard.tsx")
    assert 'post("/v1/agent/mute"' in dash
    assert 'post("/voice/mute"' not in dash
    # failure is surfaced, not a silent flip back
    toggle = dash[dash.index("const toggleMute"):]
    assert "toast(errText(e), true)" in toggle[:300]


def test_focus_existing_is_title_independent():
    rs = _read("apps/desktop/src-tauri/src/lib.rs")
    assert "EnumWindows" in rs
    assert "QueryFullProcessImageNameW" in rs
    assert "AttachThreadInput" in rs
    assert "same-executable" in rs or "same executable" in rs


def test_main_window_destroyed_quits_unless_overlay_visible():
    # v13.26.43 supersedes the .41 exemption: main-destroyed now closes
    # the overlays too and lets Tauri exit naturally (see the .43 pin
    # file). The safety property both versions share: Destroyed on main
    # must never leave a windowless process holding the mutex.
    rs = _read("apps/desktop/src-tauri/src/lib.rs")
    assert 'window.label() == "main"' in rs
    assert "WindowEvent::Destroyed" in rs
    assert '"companion-overlay"' in rs
    assert '"pc-overlay"' in rs
