"""v13.13.0 P0.1 — foreground-activation hardening regressions.

FIX 1  Honest executor evidence: a launched process is NOT a verified
       foreground window. `ok` = launch accepted; `verified` = foreground
       verified. Non-window verbs are never marked failed by this rule.
FIX 2  64-bit Win32 handle safety: pinned argtypes/restype (HWND never
       truncated), proven against a fake user32 with the REAL ctypes types,
       plus >2^32 handles flowing through the WindowManager untouched.
FIX 3  Correct window matching: identity first (pid), then class-filtered,
       suffix-ranked, newly-appeared-first title matching. A generic token
       in an unrelated window's title is never selected.
FIX 4  Own-window rect: found / not-found / rect-failure / no-Windows-API
       all degrade honestly (None) through the initialized backend.

Real-Windows proof lives in test_window_activation_win11.py (opt-in); these
mock tests prove the WORKFLOW only and must never be quoted as Windows proof.
"""
from __future__ import annotations

import ctypes
import sys
import types
from ctypes import wintypes

import pytest

from myagent.orchestration.verifier import Verifier
from myagent.policy.policy import PolicyEngine
from myagent.tools.apps import AppLauncher, WindowsLauncher
from myagent.tools.executor import Executor
from myagent.tools.window_manager import (WindowManager, _RECT, _configure_user32,
                                           _shared_enum_cb_type)

BIG_HWND = 0x0000_0001_0002_0030          # > 2^32: truncates under a 32-bit restype


# ── shared fakes ────────────────────────────────────────────────────────────
def _act(success: bool, title: str | None = "Fake Window") -> dict:
    return {"success": success, "foreground": success,
            "activated_title": title if success else None,
            "error": None if success else "Windows blocked foreground activation",
            "note": ("brought to the foreground" if success else
                     "the window was opened, but Windows did not allow bringing "
                     "it to the foreground — ask the user to switch to it")}


class FakeLauncher:
    """Simulates WindowsLauncher's evidence contract with a chosen verdict."""

    def __init__(self, *, success=True):
        self.success = success

    def launch(self, exe_id, spec):
        return {"exe_id": exe_id, "pid": 4242, "path": spec["path"],
                "window_title": "Notepad" if self.success else "",
                "launched": True, "activation": _act(self.success)}

    def start_uri(self, uri):
        return {"uri": uri, "shell_accepted": True,
                "activation": _act(self.success)}

    def open_folder(self, path):
        return {"opened": True, "path": path, "pid": 5150,
                "window_title": "Downloads" if self.success else "",
                "activation": _act(self.success)}


class BareLauncher:
    """An older-style backend that returns NO activation verdict at all."""

    def launch(self, exe_id, spec):
        return {"exe_id": exe_id, "pid": 4242, "path": spec["path"],
                "window_title": "Untitled", "launched": True}

    def start_uri(self, uri):
        return {"uri": uri, "shell_accepted": True}

    def open_folder(self, path):
        return {"opened": True, "path": path, "pid": 5150, "window_title": "X"}


def _executor(tmp_path, backend, **kw):
    return Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                    trash_dir=tmp_path / "trash",
                    launcher=AppLauncher(backend=backend), **kw)


# ── FIX 1: honest executor evidence ─────────────────────────────────────────
def test_open_app_launch_ok_but_foreground_failed_is_not_verified(tmp_path):
    ex = _executor(tmp_path, FakeLauncher(success=False))
    ev = ex.execute("open_app", {"exe_id": "notepad"})
    assert ev.ok is True                       # the launch DID happen
    assert ev.verified is False                # ...but foreground is no success
    assert ev.data["launched"] is True         # process fact preserved
    assert ev.data["launch_ok"] is True
    assert ev.data["foreground_ok"] is False
    assert ev.data["activation"]["success"] is False   # verdict preserved verbatim
    assert "foreground" in ev.note
    verdict = Verifier().verify(ev.to_dict())
    assert verdict.ok is False and verdict.status == "uncertain"


def test_open_app_foreground_verified_keeps_verified_true(tmp_path):
    ex = _executor(tmp_path, FakeLauncher(success=True))
    ev = ex.execute("open_app", {"exe_id": "notepad"})
    assert ev.ok is True and ev.verified is True
    assert ev.data["launch_ok"] is True and ev.data["foreground_ok"] is True
    assert Verifier().verify(ev.to_dict()).status == "ok"


@pytest.mark.parametrize("verb,args", [
    ("open_url", {"url": "https://www.youtube.com/watch?v=x"}),
    ("open_windows_settings", {"section": "privacy"}),
])
def test_uri_verbs_failed_foreground_never_claims_verified(tmp_path, verb, args):
    ex = _executor(tmp_path, FakeLauncher(success=False))
    ev = ex.execute(verb, args)
    assert ev.ok is True
    assert ev.verified is False
    assert ev.data["shell_accepted"] is True   # shell fact preserved separately
    assert ev.data["launch_ok"] is True and ev.data["foreground_ok"] is False
    assert Verifier().verify(ev.to_dict()).ok is False


def test_open_folder_failed_foreground_is_honest(tmp_path):
    ex = _executor(tmp_path, FakeLauncher(success=False))
    ev = ex.execute("open_folder", {"path": str(tmp_path)})
    assert ev.ok is True and ev.verified is False
    assert ev.data["opened"] is True and ev.data["launch_ok"] is True
    assert ev.data["foreground_ok"] is False


def test_play_youtube_failed_foreground_keeps_playback_facts_separate(tmp_path):
    class FakeResearcher:
        def search_web(self, query, max_results=8):
            return {"rows": [{"url": "https://www.youtube.com/watch?v=abc123",
                              "title": "a song"}]}

    ex = _executor(tmp_path, FakeLauncher(success=False), research=FakeResearcher())
    ev = ex.execute("play_youtube", {"query": "a song"})
    assert ev.ok is True                       # shell accepted the watch URL
    assert ev.verified is False                # browser window NOT verified front
    assert ev.data["shell_accepted"] is True
    assert ev.data["launch_ok"] is True and ev.data["foreground_ok"] is False


def test_missing_activation_verdict_is_unverified_not_success(tmp_path):
    ex = _executor(tmp_path, BareLauncher())
    ev = ex.execute("open_app", {"exe_id": "notepad"})
    assert ev.ok is True and ev.verified is False
    assert ev.data["foreground_ok"] is False
    assert "not verified" in ev.note


def test_non_window_verb_is_never_failed_by_the_foreground_rule(tmp_path):
    target = tmp_path / "note.txt"
    target.write_text("hello", encoding="utf-8")
    ex = _executor(tmp_path, FakeLauncher(success=False))
    ev = ex.execute("read_file", {"path": str(target)})
    assert ev.ok is True and ev.verified is True     # untouched by FIX 1


def test_verifier_refuses_forged_verified_with_failed_activation():
    # defense in depth: even a hand-built "verified" evidence cannot pass
    # when its own activation verdict says the foreground failed.
    result = {"verb": "open_url", "ok": True, "verified": True, "ms": 3,
              "data": {"url": "https://example.com", "shell_accepted": True,
                       "activation": _act(False)}}
    verdict = Verifier().verify(result)
    assert verdict.ok is False and "foreground" in verdict.reason


# ── FIX 2: 64-bit handle safety ─────────────────────────────────────────────
def _fake_user32():
    names = ("GetForegroundWindow", "EnumWindows", "GetWindowThreadProcessId",
             "GetWindowTextW", "GetClassNameW", "GetWindowTextLengthW",
             "IsWindow", "IsWindowVisible", "IsIconic", "ShowWindow",
             "SetForegroundWindow", "BringWindowToTop", "SwitchToThisWindow",
             "GetWindowRect")
    return types.SimpleNamespace(**{n: (lambda *a, **k: None) for n in names})


def test_user32_signatures_are_pinned_pointer_safe():
    u32 = _fake_user32()
    _configure_user32(u32, ctypes)
    assert u32.GetForegroundWindow.restype is wintypes.HWND
    assert u32.GetForegroundWindow.argtypes == []
    assert u32.GetWindowThreadProcessId.argtypes == [wintypes.HWND,
                                                     ctypes.POINTER(wintypes.DWORD)]
    assert u32.GetWindowThreadProcessId.restype is wintypes.DWORD
    for name in ("IsWindow", "IsWindowVisible", "IsIconic",
                 "SetForegroundWindow", "BringWindowToTop"):
        fn = getattr(u32, name)
        assert fn.argtypes == [wintypes.HWND], name
        assert fn.restype is wintypes.BOOL, name
    assert u32.ShowWindow.argtypes == [wintypes.HWND, ctypes.c_int]
    assert u32.SwitchToThisWindow.argtypes == [wintypes.HWND, wintypes.BOOL]
    assert u32.SwitchToThisWindow.restype is None
    assert u32.GetWindowRect.argtypes == [wintypes.HWND, ctypes.POINTER(_RECT)]
    assert u32.GetWindowRect.restype is wintypes.BOOL
    # v13.22.1: EnumWindows argtypes deliberately UNPINNED (the pin lived on
    # the process-global user32.EnumWindows and broke pygetwindow's and
    # AURA's other callbacks on Windows — field ArgumentError crashes);
    # the ONE shared callback type carries the full-width prototype.
    assert getattr(u32.EnumWindows, "argtypes", None) is None
    assert u32.EnumWindows.restype is wintypes.BOOL
    cb = _shared_enum_cb_type(ctypes)
    assert cb._restype_ is wintypes.BOOL
    assert list(cb._argtypes_) == [wintypes.HWND, wintypes.LPARAM]


def test_rect_is_four_32bit_longs():
    assert ctypes.sizeof(_RECT) == 16
    r = _RECT(-5, 10, 800, 600)
    assert (r.left, r.top, r.right, r.bottom) == (-5, 10, 800, 600)


class FakeApi:
    """Injected Win32Api-shaped backend with class-aware windows."""

    def __init__(self, windows, *, fg=0, rect=(0, 0, 800, 600)):
        self._windows = windows
        self.fg = fg
        self.rect = rect
        self.foregrounded: list[int] = []

    def enum_windows(self):
        return [dict(w) for w in self._windows]

    def get_foreground(self):
        return self.fg

    def is_window(self, hwnd):
        return any(w["hwnd"] == hwnd for w in self._windows)

    def show_window(self, hwnd, cmd):
        pass

    def set_foreground(self, hwnd):
        self.foregrounded.append(int(hwnd))
        self.fg = int(hwnd)
        return True

    def bring_to_top(self, hwnd):
        return True

    def switch_to(self, hwnd):
        pass

    def get_window_rect(self, hwnd):
        return self.rect


def _win(hwnd, pid, title, cls="", visible=True, iconic=False):
    return {"hwnd": hwnd, "pid": pid, "title": title, "class": cls,
            "visible": visible, "iconic": iconic}


def test_64bit_hwnd_survives_find_and_activation_verification():
    api = FakeApi([_win(BIG_HWND, 777, "My Song - YouTube - Google Chrome",
                        "Chrome_WidgetWin_1")])
    wm = WindowManager(api=api)
    found = wm.find_window(token="youtube",
                           prefer_classes=WindowsLauncher.BROWSER_CLASSES,
                           title_suffixes=WindowsLauncher.BROWSER_SUFFIXES)
    assert found is not None and found["hwnd"] == BIG_HWND and found["hwnd"] > 2**32
    res = wm.activate(pid=777)
    assert res["success"] is True
    assert res["target_hwnd"] == BIG_HWND          # never truncated to 32 bits
    assert api.foregrounded == [BIG_HWND]


def test_win32api_get_window_rect_uses_initialized_backend():
    from myagent.tools.window_manager import Win32Api
    api = Win32Api.__new__(Win32Api)               # no windll on this machine
    seen = {}

    class FakeUser32:
        def GetWindowRect(self, hwnd, rect_ptr):
            seen["hwnd_type"] = type(hwnd)
            # off-Windows wintypes stubs HWND as c_char_p; cast recovers the
            # pointer value on every platform (on Windows HWND *is* c_void_p).
            seen["hwnd"] = ctypes.cast(hwnd, ctypes.c_void_p).value
            rect = ctypes.cast(rect_ptr, ctypes.POINTER(_RECT)).contents
            rect.left, rect.top, rect.right, rect.bottom = 10, 20, 810, 620
            return 1

    api._user32 = FakeUser32()
    api._ctypes = ctypes
    assert api.get_window_rect(BIG_HWND) == (10, 20, 810, 620)
    assert seen["hwnd"] == BIG_HWND                # full 64-bit handle passed in
    assert seen["hwnd_type"] is wintypes.HWND

    class RefusingUser32:
        def GetWindowRect(self, hwnd, rect_ptr):
            return 0

    api._user32 = RefusingUser32()
    assert api.get_window_rect(BIG_HWND) is None   # refused → None, not a crash

    class ExplodingUser32:
        def GetWindowRect(self, hwnd, rect_ptr):
            raise OSError("gone")

    api._user32 = ExplodingUser32()
    assert api.get_window_rect(BIG_HWND) is None


# ── FIX 3: correct window matching ──────────────────────────────────────────
YOUTUBE_HINTS = WindowsLauncher._uri_window_hints("https://www.youtube.com/watch?v=x")


def test_youtube_matching_never_picks_an_unrelated_window():
    # z-order puts the lookalikes FIRST on purpose: ranking/filtering must win.
    api = FakeApi([
        _win(11, 501, "youtube - homework notes", "Notepad"),
        _win(12, 502, "Watch later - YouTube - Microsoft Edge", "Chrome_WidgetWin_1"),
        _win(13, 503, "My Song - YouTube - Google Chrome", "Chrome_WidgetWin_1"),
    ])
    wm = WindowManager(api=api)
    got = wm.find_window(token=YOUTUBE_HINTS["token"],
                         prefer_classes=YOUTUBE_HINTS["prefer_classes"],
                         title_suffixes=YOUTUBE_HINTS["title_suffixes"])
    assert got is not None and got["hwnd"] != 11
    assert got["class"] == "Chrome_WidgetWin_1"


def test_browser_suffix_ranking_beats_z_order():
    api = FakeApi([
        _win(21, 601, "Inbox - Microsoft Edge", "Chrome_WidgetWin_1"),
        _win(22, 602, "Edge Cases - Google Chrome", "Chrome_WidgetWin_1"),
    ])
    wm = WindowManager(api=api)
    hints = WindowsLauncher._app_window_hints(r"C:\X\msedge.exe", "edge")
    got = wm.find_window(token="edge", prefer_classes=hints["prefer_classes"],
                         title_suffixes=hints["title_suffixes"])
    assert got is not None and got["hwnd"] == 21   # the real Edge window


def test_new_window_during_launch_outranks_preexisting_browser():
    api = FakeApi([
        _win(31, 701, "Old tab - YouTube - Google Chrome", "Chrome_WidgetWin_1"),
        _win(32, 702, "New Song - YouTube - Google Chrome", "Chrome_WidgetWin_1"),
    ])
    wm = WindowManager(api=api)
    got = wm.find_window(token="youtube",
                         prefer_classes=YOUTUBE_HINTS["prefer_classes"],
                         title_suffixes=YOUTUBE_HINTS["title_suffixes"],
                         new_hwnds={32})
    assert got is not None and got["hwnd"] == 32


def test_class_hint_hard_filter_refuses_lookalikes():
    api = FakeApi([_win(41, 801, "youtube party ideas", "Notepad")])
    wm = WindowManager(api=api)
    got = wm.find_window(token="youtube",
                         prefer_classes=YOUTUBE_HINTS["prefer_classes"],
                         title_suffixes=YOUTUBE_HINTS["title_suffixes"])
    assert got is None       # honest miss beats activating the wrong window


def test_settings_and_explorer_match_by_window_class():
    api = FakeApi([
        _win(51, 901, "Settings - personal notes.txt", "Notepad++"),
        _win(52, 902, "Settings", "ApplicationFrameWindow"),
        _win(53, 903, "Downloads - Google Chrome", "Chrome_WidgetWin_1"),
        _win(54, 904, "Downloads", "CabinetWClass"),
    ])
    wm = WindowManager(api=api)
    s_hints = WindowsLauncher._uri_window_hints("ms-settings:")
    got = wm.find_window(token=s_hints["token"],
                         prefer_classes=s_hints["prefer_classes"])
    assert got is not None and got["hwnd"] == 52
    got = wm.find_window(token="Downloads", prefer_classes=("CabinetWClass",))
    assert got is not None and got["hwnd"] == 54


def test_exact_pid_identity_beats_any_token_ranking():
    api = FakeApi([
        _win(61, 111, "My Song - YouTube - Google Chrome", "Chrome_WidgetWin_1"),
        _win(62, 222, "Other - YouTube - Microsoft Edge", "Chrome_WidgetWin_1"),
    ])
    wm = WindowManager(api=api)
    got = wm.find_window(pid=222, token="youtube",
                         prefer_classes=("Chrome_WidgetWin_1",),
                         title_suffixes=("- google chrome",))
    assert got is not None and got["hwnd"] == 62   # OUR process's window wins


def test_app_and_uri_hint_mapping():
    chrome = WindowsLauncher._app_window_hints(r"C:\Google\chrome.exe", "chrome")
    assert chrome["prefer_classes"] == ("Chrome_WidgetWin_1",)
    assert chrome["title_suffixes"] == ("- google chrome",)
    edge = WindowsLauncher._app_window_hints(r"C:\Edge\msedge.exe", "edge")
    assert edge["title_suffixes"] == ("- microsoft edge",)
    fox = WindowsLauncher._app_window_hints(r"C:\FF\firefox.exe", "firefox")
    assert fox["prefer_classes"] == ("MozillaWindowClass",)
    exp = WindowsLauncher._app_window_hints(r"C:\Windows\explorer.exe", "explorer")
    assert exp["prefer_classes"] == ("CabinetWClass",)
    assert YOUTUBE_HINTS["prefer_classes"] == WindowsLauncher.BROWSER_CLASSES
    assert YOUTUBE_HINTS["token"] == "youtube"
    settings = WindowsLauncher._uri_window_hints("ms-settings:privacy")
    assert settings["prefer_classes"] == ("ApplicationFrameWindow",)


def test_start_uri_passes_identity_hints_and_snapshot(monkeypatch):
    import myagent.tools.apps as apps
    monkeypatch.setattr("os.startfile", lambda uri: None, raising=False)
    def _no_chrome(spec):
        raise apps.ToolFailed("chrome not installed (test)")
    monkeypatch.setattr(apps, "installed_path", _no_chrome)
    seen = {}

    def fake_activate(self, pid, token, timeout=1.5, *, hints=None,
                      exclude_hwnds=None):
        seen.update(pid=pid, token=token, hints=hints, exclude_hwnds=exclude_hwnds)
        return _act(True)

    monkeypatch.setattr(apps.WindowsLauncher, "activate_window", fake_activate)
    out = apps.WindowsLauncher().start_uri("https://www.youtube.com/watch?v=z")
    assert seen["pid"] is None and seen["token"] == "youtube"
    assert seen["hints"]["prefer_classes"] == WindowsLauncher.BROWSER_CLASSES
    assert seen["hints"]["title_suffixes"] == WindowsLauncher.BROWSER_SUFFIXES
    assert isinstance(seen["exclude_hwnds"], set)
    assert out["activation"]["success"] is True


# ── FIX 4: own-window rectangle ─────────────────────────────────────────────
def test_own_window_rect_found():
    api = FakeApi([_win(71, 4242, "AURA")], rect=(0, 0, 1280, 800))
    wm = WindowManager(api=api, own_pid=4242)
    assert wm.own_window_rect() == (0, 0, 1280, 800)


def test_own_window_rect_not_found():
    api = FakeApi([_win(72, 999, "Notepad")])
    wm = WindowManager(api=api, own_pid=4242)
    assert wm.own_window_rect() is None


def test_own_window_rect_retrieval_failure_is_none():
    api = FakeApi([_win(73, 4242, "AURA")], rect=None)
    wm = WindowManager(api=api, own_pid=4242)
    assert wm.own_window_rect() is None


def test_own_window_rect_backend_failure_is_none():
    class ExplodingApi(FakeApi):
        def enum_windows(self):
            raise OSError("no desktop")

    wm = WindowManager(api=ExplodingApi([]), own_pid=4242)
    assert wm.own_window_rect() is None


@pytest.mark.skipif(sys.platform == "win32",
                    reason="off-Windows honesty check; Windows enumerates for real")
def test_own_window_rect_unavailable_without_windows_api():
    assert WindowManager().own_window_rect() is None
