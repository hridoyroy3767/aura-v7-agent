"""v13.26.6 — the open_folder foreground bug (user field report 2026-12-27).

The field log showed `open_folder ok` three times (~3.4s each) while the
Explorer window stayed BEHIND the chat — the user had to alt-tab to it.
Root cause: the v13.25.13 AttachThreadInput assist attached only to the
CURRENT foreground window's thread, which Windows still refuses for a
long-lived background process; and `open_folder`'s result said only
`opened: True`, so the planner narrated success.

The fix (window_manager): assist the classic way — attach to BOTH the
target window's thread and the current foreground thread, tap Alt to clear
the foreground lock, SetForegroundWindow/BringWindowToTop while attached,
detach in `finally` — and retry the assisted attempt while it is making
progress, always verifying with GetForegroundWindow. The fix (apps):
`open_folder` now carries `foreground` + an `activation_note` so the
planner can never claim "in front" when Windows refused.

These tests drive a fake Win32 backend that models the lock: plain calls
are refused until the Alt tap lands while attached to the target thread.
"""
import os

from myagent.tools.window_manager import WindowManager

# --------------------------------------------------------------------------
# A fake Win32Api modelling the real foreground lock:
#  - set_foreground / bring_to_top / switch_to are refused while locked
#  - the lock clears only when keybd_event(Alt) fires WHILE ATTACHED to the
#    target window's thread (the v13.26.6 recipe)
#  - attaching to the foreground thread alone (the v13.25.13 recipe) does
#    NOT clear it
# --------------------------------------------------------------------------

TARGET_HWND = 4242
FG_HWND = 1111
TARGET_TID = 2222
FG_TID = 3333
CUR_TID = 9999


class _LockApi:
    """Win32Api-shaped fake with a modelling foreground lock."""

    def __init__(self):
        self.fg = FG_HWND
        self.locked = True
        self.attached: set[int] = set()
        self.alt_tapped_attached_to_target = False
        self.detach_calls = 0
        self.assist_calls = 0
        # shims so the REAL _assisted_foreground recipe runs against this
        # fake: _user32 is the fake itself (it exposes AttachThreadInput /
        # keybd_event / GetWindowThreadProcessId), _ctypes.windll.kernel32
        # reports our modelled current thread id.
        import types as _types
        self._user32 = self
        self._ctypes = _types.SimpleNamespace(
            windll=_types.SimpleNamespace(
                kernel32=_types.SimpleNamespace(
                    GetCurrentThreadId=lambda: CUR_TID)))

    # -- window enumeration surface (WindowManager reads these) -----------
    def enum_windows(self):
        return [{"hwnd": TARGET_HWND, "pid": 7, "title": "Downloads",
                 "class": "CabinetWClass", "visible": True, "iconic": False}]

    def is_window(self, hwnd):
        return hwnd == TARGET_HWND

    def is_window_visible(self, hwnd):
        return True

    def show_window(self, hwnd, cmd):
        pass

    # -- foreground surface -------------------------------------------------
    def get_foreground(self):
        return self.fg

    def switch_to(self, hwnd):
        if not self.locked:
            self.fg = hwnd

    def set_foreground(self, hwnd):
        if self.locked:
            return False
        self.fg = hwnd
        return True

    def bring_to_top(self, hwnd):
        if self.locked:
            return False
        self.fg = hwnd
        return True

    # -- the assisted path: mirrors the v13.26.6 recipe --------------------
    def foreground_assisted(self, hwnd):
        self.assist_calls += 1
        from myagent.tools import window_manager as wm
        # the REAL recipe, driven against this fake's lock model
        return wm._assisted_foreground(self, hwnd)

    # -- user32-shaped surface used by the real recipe ----------------------
    def _tid_of(self, hwnd):
        return {TARGET_HWND: TARGET_TID, FG_HWND: FG_TID}.get(hwnd, 0)

    def AttachThreadInput(self, cur, other, attach):
        if attach:
            self.attached.add(other)
        else:
            self.attached.discard(other)
            self.detach_calls += 1
        return True

    def keybd_event(self, vk, scan, flags, extra):
        if vk == 0x12 and flags == 0 and TARGET_TID in self.attached:
            self.alt_tapped_attached_to_target = True
            self.locked = False

    def GetWindowThreadProcessId(self, hwnd, pid_ptr):
        # the real recipe passes a wintypes.HWND; on this Linux sandbox
        # int(HWND) misbehaves, so read .value (on Windows both work).
        return self._tid_of(getattr(hwnd, "value", hwnd) or 0)

    def GetCurrentThreadId(self):
        return CUR_TID


def test_assisted_recipe_lifts_the_lock_and_foregrounds():
    """End-to-end through WindowManager.activate: plain sequence refused,
    assisted recipe (attach to target thread + Alt tap) succeeds, verified."""
    api = _LockApi()
    res = WindowManager(api=api).activate(pid=7, token="Downloads",
                                          timeout=1.0, retries=0)
    assert res["success"] is True and res["foreground"] is True
    assert api.alt_tapped_attached_to_target is True
    assert api.fg == TARGET_HWND
    # every attach was detached (finally): no leaked attachments
    assert api.attached == set()


def test_attach_to_foreground_thread_alone_does_not_lift_the_lock():
    """The v13.25.13 recipe (attach only to the foreground thread) is
    modelled as still-refused — this is the field bug."""
    api = _LockApi()
    # old recipe: attach to FG thread only, tap Alt, set foreground
    api.AttachThreadInput(CUR_TID, FG_TID, True)
    api.keybd_event(0x12, 0, 0, 0)
    ok = api.set_foreground(TARGET_HWND)
    api.AttachThreadInput(CUR_TID, FG_TID, False)
    assert ok is False and api.locked is True


def test_assisted_attempt_retries_until_verified():
    """A backend whose assisted call reports success but needs a second
    pass (foreground changes only on the 2nd verified attempt) still ends
    foreground=True — and stops as soon as verification passes."""
    from myagent.tools.window_manager import WindowManager as WM

    class _FlakyAssisted(_LockApi):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def foreground_assisted(self, hwnd):
            self.calls += 1
            if self.calls == 1:
                return True           # claims success, nothing changed
            return super().foreground_assisted(hwnd)

    api = _FlakyAssisted()
    res = WM(api=api).activate(pid=7, token="Downloads", timeout=1.0, retries=0)
    assert res["foreground"] is True
    assert api.calls >= 2


def test_honest_false_when_lock_never_lifts():
    """If even the assisted recipe is refused, foreground stays False —
    never a fabricated success."""

    class _HardRefuse(_LockApi):
        def keybd_event(self, vk, scan, flags, extra):
            pass                      # Alt tap ignored: lock stays forever

    api = _HardRefuse()
    res = WindowManager(api=api).activate(pid=7, token="Downloads",
                                          timeout=1.0, retries=0)
    assert res["success"] is False and res["foreground"] is False


def test_open_folder_result_carries_foreground_verdict():
    """apps.WindowsLauncher.open_folder must surface `foreground` and an
    activation_note so the planner cannot narrate a background window as
    success (the field symptom)."""
    from myagent.tools import apps as apps_mod
    from myagent.tools.apps import WindowsLauncher

    launcher = WindowsLauncher.__new__(WindowsLauncher)
    launcher.activate_window = lambda *a, **k: {
        "success": False, "foreground": False, "activated_title": "Downloads",
        "window_found": True}
    launcher._hwnd_snapshot = lambda: set()
    launcher._wait_window = lambda pid, timeout=3.0: "Downloads"

    import subprocess
    real_popen = subprocess.Popen
    apps_mod_installed = apps_mod.installed_path
    try:
        apps_mod.installed_path = lambda spec: "C:\\Windows\\explorer.exe"

        class _P:
            pid = 5150

        subprocess.Popen = lambda *a, **k: _P()
        out = launcher.open_folder("C:\\Users\\x\\Downloads")
    finally:
        subprocess.Popen = real_popen
        apps_mod.installed_path = apps_mod_installed

    assert out["opened"] is True
    assert out["foreground"] is False
    assert "background" in out["activation_note"]
    assert "do NOT claim" in out["activation_note"]


def test_open_folder_note_says_in_front_when_verified():
    from myagent.tools import apps as apps_mod
    from myagent.tools.apps import WindowsLauncher

    launcher = WindowsLauncher.__new__(WindowsLauncher)
    launcher.activate_window = lambda *a, **k: {
        "success": True, "foreground": True, "activated_title": "Downloads",
        "window_found": True}
    launcher._hwnd_snapshot = lambda: set()
    launcher._wait_window = lambda pid, timeout=3.0: "Downloads"

    import subprocess
    real_popen = subprocess.Popen
    apps_mod_installed = apps_mod.installed_path
    try:
        apps_mod.installed_path = lambda spec: "C:\\Windows\\explorer.exe"

        class _P:
            pid = 5151

        subprocess.Popen = lambda *a, **k: _P()
        out = launcher.open_folder("C:\\Users\\x\\Downloads")
    finally:
        subprocess.Popen = real_popen
        apps_mod.installed_path = apps_mod_installed

    assert out["foreground"] is True
    assert "in front" in out["activation_note"]
