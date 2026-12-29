"""v13.26.25 — permanent black-screen fix, pinned.

v13.26.23 forced html/body transparent in the overlay document but
missed #root, which carries the same opaque theme background
(`html,body,#root{background:var(--bg-app)}`) fullscreen — black in dark
theme, which is exactly the field report ("whenever I turn on dark mode,
this happens": the theme toggle is a settings PUT, and every PUT called
syncPcOverlay() → created the fullscreen window). v13.26.24's GPU switch
could not help: the page genuinely paints opaque. Pins: #root transparent
via CSS :has + inline JS, and overlay CREATION gated to the pc.action
path only (settings saves reposition/hide, never create).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_root_transparent_in_overlay_document():
    css = _read("apps/desktop/src/gen1/styles.css")
    assert "#root:has(.pcov-root)" in css
    assert "background:transparent!important" in css
    assert ".pcov-root{position:fixed;inset:0;overflow:hidden;pointer-events:none;font-family:var(--sans);background:transparent}" in css


def test_main_forces_root_transparent_inline():
    main_tsx = _read("apps/desktop/src/main.tsx")
    assert "getElementById('root')" in main_tsx
    assert "rootEl.style.background = 'transparent'" in main_tsx


def test_overlay_creation_gated_to_pc_action():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    assert "let pcOverlayCreated = false" in shim
    assert "async function syncPcOverlay(create = false)" in shim
    assert "await syncPcOverlay(true)" in shim
    # creation requires both the create flag and the want switch
    seg_at = shim.index("async function syncPcOverlay")
    seg = shim[seg_at:seg_at + 900]
    assert "want && (create || pcOverlayCreated)" in seg
