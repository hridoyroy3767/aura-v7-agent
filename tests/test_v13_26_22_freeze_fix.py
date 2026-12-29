"""v13.26.22 — the field freeze fix, pinned at the source level.

Field report (v13.26.21 build): app stuck at STARTING, window buttons
dead, overlay window "(Not Responding)". Python runtime booted fine
(session logs reached pipe-listen). Root cause: sync Tauri commands run
on the host main thread, and pc_overlay_show's WebviewWindowBuilder::
build() waits for the window-created event on that same thread — a
self-deadlock, fired at every boot (overlay defaults on). Same class:
set_launch_at_login (reg.exe waits) and secret_protection_status
(keyring RPC) were sync. Pins: all three are async now (spawn_blocking /
run_on_main_thread, the house pattern of provider_key_status), and the
frontend boot sequence no longer creates the overlay window at all.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_overlay_window_created_on_main_thread_from_async_command():
    src = _read("apps/desktop/src-tauri/src/pc_control.rs")
    assert "pub async fn pc_overlay_show" in src
    assert "pub fn pc_overlay_show" not in src
    assert "run_on_main_thread" in src
    assert "pub async fn pc_overlay_hide" in src
    assert "pub async fn configure_emergency_shortcut" in src


def test_reg_waits_off_main_thread():
    src = _read("apps/desktop/src-tauri/src/autostart.rs")
    assert "pub async fn set_launch_at_login" in src
    assert "spawn_blocking" in src


def test_keyring_probe_off_main_thread():
    src = _read("apps/desktop/src-tauri/src/provider_credentials.rs")
    assert "pub async fn secret_protection_status" in src
    assert "pub fn secret_protection_status" not in src


def test_boot_sequence_never_creates_overlay_window():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    start = shim.index("void maybeAutoStartAgent(); }, 900);")
    end = shim.index("logLine('INFO', 'service', 'AURA bridge ready')", start)
    boot = shim[start:end]
    # boot hides (no-op when absent) and emits config — it must NOT create
    assert "pc_overlay_hide" in boot
    assert "syncPcOverlay()" not in boot


def test_pc_action_shows_before_it_emits():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    action_at = shim.index("kind === 'pc.action'")
    show_at = shim.index("await syncPcOverlay(true)", action_at)
    emit_at = shim.index("tauriEmit('aura-pc-action', payload)", action_at)
    assert show_at < emit_at


def test_agent_start_has_bounded_wait():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    assert "did not respond within 30 seconds" in shim
    assert "Stop timed out" in shim
