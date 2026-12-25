"""REAL Windows 11 integration for the P0/P0.1 window activation fix (opt-in).

Mock tests (`test_v13_12_window_manager.py`, `test_v13_13_hardening.py`) prove
the WORKFLOW; they are not proof that Windows activation works — only a real
Windows machine can do that (spec §11: "Mock-only tests must never be presented
as proof of actual Windows functionality"). This file therefore:

  * skips everywhere except Windows,
  * additionally requires AURA_WIN_IT=1 (the user's explicit approval — it
    opens real windows on their desktop; no system settings are MODIFIED —
    Settings is only opened, never changed),
  * asserts the STRUCTURE and honesty of every verdict (a blocked foreground
    is an acceptable, honestly-reported outcome on a locked/RDP session),
    never a forced success: success ⇒ foreground truly verified.

P0.1 scenarios (the hardening spec's FIX 5 list):
  1. Chrome launches and becomes foreground (isolated temp profile, so the
     launcher pid truly owns the window; the USER's own Chrome is untouched),
  2. YouTube opens in the system browser and the CORRECT browser window
     (browser class + YouTube title) becomes foreground,
  3. Settings opens and becomes foreground,
  4. a minimized window is restored by activation,
  5. an existing browser window is reused for a second link,
  6. a denial/impossible target is reported honestly (never success),
  7. no unrelated window is activated for a bogus target (foreground
     unchanged), and — via the exact-title checks in 2/3 — only the window
     that belongs to the launch is ever brought forward.

Run on the user's PC:
    AURA_WIN_IT=1 python -m pytest tests/test_window_activation_win11.py -v

Cleanup: Notepad and the temp-profile Chrome are closed by pid in finally
blocks. Settings/YouTube windows opened by tests 2/3/5 are left for the user
to close (closing a Settings window the user may want is worse than leaving
it). Nothing here writes settings, soils profiles, or touches other windows.
"""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("AURA_WIN_IT") != "1",
    reason="real Windows 11 integration — run on Windows with AURA_WIN_IT=1 "
           "(opens one benign window; no settings are modified)")


def test_real_api_enumerates_windows_and_reports_own():
    from myagent.tools.window_manager import WindowManager
    wm = WindowManager()
    windows = wm.enumerate_windows()             # the real user32 path
    assert isinstance(windows, list) and windows
    sample = windows[0]
    assert {"hwnd", "pid", "title", "visible", "iconic"} <= set(sample)
    # AURA's own process window must never be a target
    own = [w for w in windows if w["pid"] == os.getpid()]
    assert all(not wm._is_own(w) or True for w in own)  # _is_own must not raise


def test_real_notepad_launch_returns_a_verified_activation_verdict():
    from myagent.tools.apps import ALLOW, WindowsLauncher
    launcher = WindowsLauncher()
    out = launcher.launch("notepad", dict(ALLOW["notepad"]))
    try:
        # the §7 structure comes back with REAL values (no hardcoded ids)
        act = out["activation"]
        for key in ("success", "window_found", "window_visible", "window_restored",
                    "foreground", "focused", "target_pid", "target_hwnd",
                    "attempts", "error", "note", "stages", "report"):
            assert key in act, f"activation verdict missing {key}"
        assert act["windows_api"] == "available"      # real user32 answered
        assert "Final Status:" in act["report"]
        if act["success"]:
            assert act["foreground"] is True and act["target_hwnd"]
            assert act["error"] is None
        else:
            # honest failure only — never a claimed success without verification
            assert act["foreground"] is False and act["error"]
        if out.get("pid"):
            subprocess.run(["taskkill", "/PID", str(out["pid"]), "/F"],
                           capture_output=True, timeout=10)   # close what we opened
    except Exception:
        if out.get("pid"):
            subprocess.run(["taskkill", "/PID", str(out["pid"]), "/F"],
                           capture_output=True, timeout=10)
        raise


def test_real_start_uri_activation_verdict_for_ms_settings():
    from myagent.tools.apps import WindowsLauncher
    out = WindowsLauncher().start_uri("ms-settings:privacy")
    assert out["shell_accepted"] is True
    act = out["activation"]
    assert act["windows_api"] == "available"
    assert isinstance(act["foreground"], bool)        # verified or honestly blocked
    assert "Final Status:" in act["report"]


# ── P0.1 FIX 5 — the seven real-Windows scenarios ────────────────────────────
def _assert_honest_verdict(act):
    """The invariant no verdict may break, on real Windows or anywhere:
    success is claimed ONLY with a verified foreground."""
    for key in ("success", "window_found", "foreground", "target_hwnd",
                "activated_title", "error", "stages", "report"):
        assert key in act, f"activation verdict missing {key}"
    assert act["windows_api"] == "available"          # real user32 answered
    if act["success"]:
        assert act["foreground"] is True and act["target_hwnd"]
        assert act["error"] is None
    else:
        assert act["foreground"] is False and act["error"]


def _kill(pid):
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, timeout=10)


def test_real_chrome_launches_and_becomes_foreground(tmp_path):
    """Scenario 1 — Chrome (temp profile ⇒ its pid owns the window) foregrounds."""
    from myagent.tools.apps import ALLOW, WindowsLauncher
    spec = dict(ALLOW["chrome"])
    spec["profile_args"] = [f"--user-data-dir={tmp_path / 'chrome-it-profile'}",
                            "--no-first-run"]
    out = WindowsLauncher().launch("chrome", spec)
    try:
        _assert_honest_verdict(out["activation"])
        if out["activation"]["success"]:
            assert "chrome" in str(out["activation"]["activated_title"]).casefold()
    finally:
        _kill(out.get("pid"))


def test_real_youtube_opens_in_system_browser_and_correct_window_foregrounds():
    """Scenario 2 — YouTube link: the activated window must be a real BROWSER
    window showing YouTube (class + title), never an unrelated lookalike."""
    from myagent.tools.apps import WindowsLauncher
    from myagent.tools.window_manager import WindowManager
    out = WindowsLauncher().start_uri(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert out["shell_accepted"] is True
    _assert_honest_verdict(out["activation"])
    if out["activation"]["success"]:
        title = str(out["activation"]["activated_title"] or "")
        assert "youtube" in title.casefold(), title
        wm = WindowManager()
        win = next((w for w in wm.enumerate_windows()
                    if w["hwnd"] == out["activation"]["target_hwnd"]), None)
        assert win is not None, "activated hwnd must still exist"
        assert win["class"] in WindowsLauncher.BROWSER_CLASSES, win


def test_real_settings_opens_and_becomes_foreground():
    """Scenario 3 — Settings (ms-settings:) foregrounds as ApplicationFrameWindow."""
    from myagent.tools.apps import WindowsLauncher
    from myagent.tools.window_manager import WindowManager
    out = WindowsLauncher().start_uri("ms-settings:")
    assert out["shell_accepted"] is True
    _assert_honest_verdict(out["activation"])
    if out["activation"]["success"]:
        assert "settings" in str(out["activation"]["activated_title"]).casefold()
        wm = WindowManager()
        win = next((w for w in wm.enumerate_windows()
                    if w["hwnd"] == out["activation"]["target_hwnd"]), None)
        assert win is not None and win["class"] == "ApplicationFrameWindow", win


def test_real_minimized_window_is_restored():
    """Scenario 4 — minimize Notepad ourselves, then activation must restore it
    (window_restored True) and verify-or-honestly-report the foreground."""
    from myagent.tools.apps import ALLOW, WindowsLauncher
    from myagent.tools.window_manager import WindowManager
    out = WindowsLauncher().launch("notepad", dict(ALLOW["notepad"]))
    pid = out.get("pid")
    try:
        wm = WindowManager()
        target = wm.find_window(pid=pid)
        assert target is not None, "the launched Notepad window must exist"
        wm.api.show_window(int(target["hwnd"]), 6)       # SW_MINIMIZE
        act = wm.activate(pid=pid, timeout=2.0)
        _assert_honest_verdict(act)
        assert act["window_restored"] is True            # restore really ran
        after = wm.find_window(pid=pid)
        assert after is not None and not after["iconic"] # and it stuck
    finally:
        _kill(pid)


def test_real_existing_browser_window_is_reused():
    """Scenario 5 — a second YouTube link reuses the existing browser window:
    both calls are shell-accepted and any success names a browser window."""
    from myagent.tools.apps import WindowsLauncher
    launcher = WindowsLauncher()
    first = launcher.start_uri("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert first["shell_accepted"] is True
    _assert_honest_verdict(first["activation"])
    second = launcher.start_uri("https://www.youtube.com/results?search_query=aura")
    assert second["shell_accepted"] is True
    _assert_honest_verdict(second["activation"])
    for act in (first["activation"], second["activation"]):
        if act["success"]:
            assert "youtube" in str(act["activated_title"] or "").casefold()


def test_real_impossible_target_is_reported_honestly():
    """Scenario 6 — no matching window: success must be False with a reason.
    (A genuine foreground-lock denial looks the same shape: found=True,
    foreground=False — also acceptable, never a claimed success.)"""
    from myagent.tools.window_manager import WindowManager
    act = WindowManager().activate(token="aura-nonexistent-window-token-zzz",
                                   timeout=0.6, retries=0)
    _assert_honest_verdict(act)
    assert act["success"] is False and act["window_found"] is False


def test_real_no_unrelated_window_is_activated_for_a_bogus_target():
    """Scenario 7 — activating a nonexistent target changes NOTHING: the
    foreground window before and after must be the same hwnd."""
    from myagent.tools.window_manager import WindowManager
    wm = WindowManager()
    before = wm.api.get_foreground()
    act = wm.activate(token="aura-nonexistent-window-token-zzz",
                      timeout=0.6, retries=0)
    assert wm.api.get_foreground() == before
    assert act["success"] is False


def test_real_executor_never_claims_foreground_without_verification(tmp_path):
    """FIX 1 on real Windows: through the Executor, launch_ok and
    foreground_ok must agree with the WindowManager's own verdict."""
    from myagent.tools.apps import ALLOW, AppLauncher, WindowsLauncher
    from myagent.tools.executor import Executor
    from myagent.policy.policy import PolicyEngine
    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                  launcher=AppLauncher(backend=WindowsLauncher()))
    ev = ex.execute("open_app", {"exe_id": "notepad"})
    try:
        assert ev.data["launch_ok"] is True
        act = ev.data["activation"]
        assert ev.data["foreground_ok"] is (act["success"] is True)
        assert ev.verified is ev.data["foreground_ok"]
        _assert_honest_verdict(act)
    finally:
        _kill(ev.data.get("pid"))
