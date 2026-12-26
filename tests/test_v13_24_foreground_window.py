"""v13.24 — foreground-window regression (user field report): the launcher's
pre-launch HWND snapshot was forwarded AS `new_hwnds`, so WindowManager's
+100 'appeared during this launch' bonus landed on PRE-EXISTING windows and
the genuinely new one got nothing — exactly inverted. The seam now computes
`new_hwnds = current_hwnds - before_hwnds`. These tests pin the diff at the
seam and prove the end ranking through the REAL WindowManager scoring.

Sandbox honesty: like test_v13_13_hardening, these prove the workflow and
ranking logic against a fake Win32 backend — real Windows foreground proof
stays with the opt-in Win11 rig.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import myagent.tools.apps as apps
from myagent.tools.apps import WindowsLauncher
from myagent.tools.window_manager import WindowManager


class FakeApi:
    """Injected Win32Api-shaped backend (mirrors test_v13_13's fake)."""

    def __init__(self, windows):
        self._windows = windows

    def enum_windows(self):
        return [dict(w) for w in self._windows]

    def get_foreground(self):
        return 0

    def is_window(self, hwnd):
        return any(w["hwnd"] == hwnd for w in self._windows)

    def show_window(self, hwnd, cmd):
        pass

    def set_foreground(self, hwnd):
        return True

    def bring_to_top(self, hwnd):
        return True

    def switch_to(self, hwnd):
        pass

    def get_window_rect(self, hwnd):
        return (0, 0, 800, 600)


def _win(hwnd, pid, title, cls="", visible=True, iconic=False):
    return {"hwnd": hwnd, "pid": pid, "title": title, "class": cls,
            "visible": visible, "iconic": iconic}


OLD = _win(31, 701, "Old tab - YouTube - Google Chrome", "Chrome_WidgetWin_1")
NEW = _win(32, 702, "New Song - YouTube - Google Chrome", "Chrome_WidgetWin_1")
BROWSER_HINTS = {"prefer_classes": WindowsLauncher.BROWSER_CLASSES,
                 "title_suffixes": WindowsLauncher.BROWSER_SUFFIXES}


class Recorder:
    """WindowManager stand-in wired to the REAL WindowManager scoring.

    `enumerate_windows` walks a script of snapshots (before-launch, then
    after-launch); `activate` records its kwargs and ranks with the real
    find_window over the after-launch picture.
    """

    def __init__(self, script, after):
        self._script = [list(s) for s in script]
        self._after = after
        self._real = WindowManager(api=FakeApi(after))
        self.activate_kwargs: dict | None = None

    def enumerate_windows(self):
        if self._script:
            return [dict(w) for w in self._script.pop(0)]
        return [dict(w) for w in self._after]

    def activate(self, pid=None, token=None, **kwargs):
        self.activate_kwargs = {"pid": pid, "token": token, **kwargs}
        found = self._real.find_window(
            pid=pid, token=token,
            prefer_classes=kwargs.get("prefer_classes"),
            title_suffixes=kwargs.get("title_suffixes"),
            new_hwnds=kwargs.get("new_hwnds"))
        return {"success": found is not None,
                "activated_title": found["title"] if found else None,
                "hwnd": found["hwnd"] if found else None}


def _wire(monkeypatch, recorder):
    monkeypatch.setattr(apps, "WindowManager", lambda *a, **k: recorder)


# ── the seam itself ────────────────────────────────────────────────────────

def test_activate_window_passes_the_diff_not_the_snapshot(monkeypatch):
    rec = Recorder(script=[[OLD, NEW]], after=[OLD, NEW])
    _wire(monkeypatch, rec)
    out = WindowsLauncher().activate_window(None, "youtube", hints=BROWSER_HINTS,
                                            exclude_hwnds={31})
    assert rec.activate_kwargs is not None
    assert rec.activate_kwargs["new_hwnds"] == {32}          # current - before
    assert out["activated_title"] == NEW["title"]            # fresh window wins
    assert out["hwnd"] == 32


def test_without_a_snapshot_there_is_no_fresh_bonus(monkeypatch):
    rec = Recorder(script=[], after=[OLD, NEW])
    _wire(monkeypatch, rec)
    out = WindowsLauncher().activate_window(None, "youtube", hints=BROWSER_HINTS,
                                            exclude_hwnds=None)
    assert rec.activate_kwargs is not None
    assert rec.activate_kwargs["new_hwnds"] is None
    # equal scores -> z-order: the OLD window (listed first) wins the tie,
    # which is exactly why the fresh bonus matters when a snapshot exists
    assert out["hwnd"] == 31


def test_failed_before_snapshot_means_everyone_is_equally_fresh(monkeypatch):
    rec = Recorder(script=[[OLD, NEW]], after=[OLD, NEW])
    _wire(monkeypatch, rec)
    out = WindowsLauncher().activate_window(None, "youtube", hints=BROWSER_HINTS,
                                            exclude_hwnds=set())
    assert rec.activate_kwargs is not None
    assert rec.activate_kwargs["new_hwnds"] == {31, 32}      # no distortion: bonus for all
    assert out["hwnd"] == 31                                 # tie -> z-order, as before


# ── both production paths ──────────────────────────────────────────────────

def test_start_uri_activates_the_new_browser_window(monkeypatch):
    rec = Recorder(script=[[OLD], [OLD, NEW]], after=[OLD, NEW])
    _wire(monkeypatch, rec)
    monkeypatch.setattr("os.startfile", lambda uri: None, raising=False)
    out = WindowsLauncher().start_uri("https://www.youtube.com/watch?v=z")
    assert rec.activate_kwargs is not None
    assert rec.activate_kwargs["new_hwnds"] == {32}
    assert out["activated_window"] == NEW["title"]
    assert out["activation"]["hwnd"] == 32


def test_launch_activates_the_new_window(monkeypatch):
    rec = Recorder(script=[[OLD], [OLD, NEW]], after=[OLD, NEW])
    _wire(monkeypatch, rec)
    monkeypatch.setattr(apps, "installed_path", lambda spec: r"C:\Apps\chrome.exe")
    monkeypatch.setattr(WindowsLauncher, "_app_window_hints",
                        staticmethod(lambda path, exe_id: dict(BROWSER_HINTS)))
    monkeypatch.setattr(WindowsLauncher, "_wait_window",
                        staticmethod(lambda pid, timeout=3.0: NEW["title"]))

    class _Proc:
        pid = 702

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _Proc())
    out = WindowsLauncher().launch("chrome", {"path": r"C:\Apps\chrome.exe"})
    assert rec.activate_kwargs is not None
    assert rec.activate_kwargs["new_hwnds"] == {32}
    assert out["activated_window"] == NEW["title"]
    assert out["activation"]["hwnd"] == 32
