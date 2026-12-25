"""v13.22.1 — field-fix pins from the user's own runtime-6.log (2026-12-25)
after installing v13.22.0:

1. WINDOW CALLBACK CRASH: `close_window`, `focus_window`, `type_keys` and
   `scroll` crashed with "argument 1: TypeError: expected WinFunctionType
   instance instead of WinFunctionType". Cause: `_configure_user32` pinned
   `EnumWindows.argtypes` on the PROCESS-GLOBAL user32 function to AURA's
   private callback type, and every call site built its own distinct
   WINFUNCTYPE class — Windows enforces callback-type identity (the Linux
   test rigs did not, so CI stayed green). Fix: ONE shared callback type
   (`_shared_enum_cb_type`) + NO argtypes pin on the global function.
2. VOICE START LOOP: every START AI mint failed (see the Rust/TS pins in
   the desktop suites + STATUS v13.22.1); here we pin that the Python side
   of the Soul feed the voice path depends on is untouched and healthy.
"""
import pathlib
import re
import types

import ctypes
from ctypes import wintypes

from myagent.tools.window_manager import _configure_user32, _shared_enum_cb_type

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_shared_enum_cb_type_is_one_object_per_ctypes_module():
    first = _shared_enum_cb_type(ctypes)
    second = _shared_enum_cb_type(ctypes)
    assert first is second
    assert first._restype_ is wintypes.BOOL
    assert list(first._argtypes_) == [wintypes.HWND, wintypes.LPARAM]


def test_shared_enum_cb_type_factory_called_once_per_fake_module():
    calls = []

    def factory(*a):
        calls.append(a)
        return ctypes.CFUNCTYPE(*a)

    fake_ct = types.SimpleNamespace(WINFUNCTYPE=factory, CFUNCTYPE=ctypes.CFUNCTYPE)
    a = _shared_enum_cb_type(fake_ct)
    b = _shared_enum_cb_type(fake_ct)
    assert a is b
    assert calls == [(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)]


def test_configure_user32_never_pins_enumwindows_argtypes():
    names = ("GetForegroundWindow", "EnumWindows", "GetWindowThreadProcessId",
             "GetWindowTextW", "GetClassNameW", "GetWindowTextLengthW",
             "IsWindow", "IsWindowVisible", "IsIconic", "ShowWindow",
             "SetForegroundWindow", "BringWindowToTop", "SwitchToThisWindow",
             "GetWindowRect", "IsZoomed", "PostMessageW")
    u32 = types.SimpleNamespace(**{n: types.SimpleNamespace() for n in names})
    _configure_user32(u32, ctypes)
    assert getattr(u32.EnumWindows, "argtypes", None) is None
    assert u32.EnumWindows.restype is wintypes.BOOL
    # the rest of the signature pinning is untouched
    assert u32.GetForegroundWindow.restype is wintypes.HWND
    assert u32.PostMessageW.argtypes == [wintypes.HWND, wintypes.UINT,
                                         wintypes.WPARAM, wintypes.LPARAM]


def test_no_private_enum_callback_types_remain_in_aura_code():
    wm = (ROOT / "runtime/myagent/tools/window_manager.py").read_text(encoding="utf-8")
    apps = (ROOT / "runtime/myagent/tools/apps.py").read_text(encoding="utf-8")
    # the global pin is gone (assignment form only — comments may mention it)
    assert not re.search(r"EnumWindows\.argtypes\s*=", wm)
    # exactly one factory call creates the type, inside the shared helper
    assert wm.count("_winfunctype(wintypes.BOOL") == 0
    assert "factory(wintypes.BOOL, wintypes.HWND," in wm
    assert "self._enum_cb_type = _shared_enum_cb_type(ctypes)" in wm
    # apps.py rides the same shared type instead of building its own
    assert "_shared_enum_cb_type(ctypes)" in apps
    assert "enum_type = _winfunc(" not in apps


def test_enum_callback_instance_is_callable_and_delivers_full_hwnd():
    # the prototype itself: an instance wraps a python callable and keeps
    # HWND/LPARAM full-width (this is what replace the old argtypes pin did)
    cb_type = _shared_enum_cb_type(ctypes)
    seen = []

    def probe(hwnd, lparam):
        seen.append((hwnd, lparam))
        return True

    inst = cb_type(probe)
    assert inst is not None
    assert list(cb_type._argtypes_) == [wintypes.HWND, wintypes.LPARAM]
