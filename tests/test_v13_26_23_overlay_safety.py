"""v13.26.23 — the black-screen fix, pinned.

Field report (v13.26.22 build): installing/launching turned the whole
display black. Chain: every settings PUT calls syncPcOverlay() →
pc_overlay_show created the fullscreen overlay window VISIBLE (v13.26.22
made creation deadlock-free, so it now actually appeared) → the overlay
document loads the global stylesheet, whose html/body background is the
app's opaque dark color → a fullscreen near-black window over the whole
monitor. Pins: the window is created hidden, visibility follows only the
webview's own pc_overlay_ready ack (exactly one win.show() in the host),
the overlay document forces transparent backgrounds, and the emergency
stop always hides the overlay.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_overlay_created_hidden_and_shown_only_by_ready_ack():
    src = _read("apps/desktop/src-tauri/src/pc_control.rs")
    assert ".visible(false)" in src
    assert "pub async fn pc_overlay_ready" in src
    # exactly one show site in the whole host file: inside pc_overlay_ready
    assert src.count("win.show()") == 1
    ready_at = src.index("pub async fn pc_overlay_ready")
    assert src.index("win.show()", ready_at) > ready_at
    lib = _read("apps/desktop/src-tauri/src/lib.rs")
    assert "pc_control::pc_overlay_ready," in lib


def test_overlay_document_is_transparent():
    main_tsx = _read("apps/desktop/src/main.tsx")
    assert "document.documentElement.style.background = 'transparent'" in main_tsx
    assert "document.body.style.background = 'transparent'" in main_tsx


def test_overlay_webview_acks_readiness():
    overlay = _read("apps/desktop/src/bridge/PcOverlay.tsx")
    assert "invoke('pc_overlay_ready')" in overlay
    assert "readyAck" in overlay


def test_emergency_stop_hides_overlay():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    start = shim.index("async function handleEmergencyStop")
    segment = shim[start:start + 600]
    assert "pc_overlay_hide" in segment
