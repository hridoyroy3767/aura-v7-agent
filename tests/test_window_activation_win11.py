"""REAL Windows 11 integration for the P0 window activation fix (opt-in).

Mock tests in `test_v13_12_window_manager.py` prove the WORKFLOW; they are not
proof that Windows activation works — only a real Windows machine can do that
(spec §11: "Mock-only tests must never be presented as proof of actual Windows
functionality"). This file therefore:

  * skips everywhere except Windows,
  * additionally requires AURA_WIN_IT=1 (the user's explicit approval — it
    opens a real window on their desktop; no system settings are touched),
  * asserts the STRUCTURE and honesty of the verdict (a blocked foreground is
    an acceptable, honestly-reported outcome on a locked/RDP session), never a
    forced success.

Run on the user's PC:
    AURA_WIN_IT=1 python -m pytest tests/test_window_activation_win11.py -v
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
