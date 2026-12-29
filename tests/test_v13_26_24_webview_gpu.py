"""v13.26.24 — WebView2 software rendering, pinned.

Field report on v13.26.23: a few seconds after launch (boot settings
write-back → syncPcOverlay → ready-ack show) the display went black
again — screenshot shows the overlay outline painted at the screen
edges over a black fill. The overlay page is fully transparent
(v13.26.23), so the remaining failure is the compositor: WebView2
hardware acceleration drops alpha on this GPU/driver and paints the
transparent window opaque black. The fix is process-level: set
WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--disable-gpu before the first
webview is created (lib.rs run() head), taking the software path.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

ROOT = Path(__file__).resolve().parents[1]


def test_disable_gpu_env_set_before_builder():
    lib = (ROOT / "apps/desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    needle = 'set_var("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--disable-gpu")'
    assert lib.count(needle) == 1
    # must be set before the Tauri builder creates any webview
    assert lib.index(needle) < lib.index("tauri::Builder::default()")
    # and at the very head of run(), not buried in setup
    run_at = lib.index("pub fn run()")
    assert run_at < lib.index(needle) < run_at + 1200
