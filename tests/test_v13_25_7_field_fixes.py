"""v13.25.7 — field fixes (user report 2026-12-26):
1. open/show: windows opened by voice stayed behind AURA (title-token timing)
   → class-only activation fallback in find_window + start_uri.
2. browser: links opened in Edge (system default) → Chrome-first, always.
3. music: play_youtube fell back to the results page (search rows carried no
   watch URLs) → direct top-result resolution from the results page itself.

The Windows API / network sit behind injected fakes/monkeypatches; the real
Chrome/foreground behaviour is hardware-verified only on the user's PC.
"""
from __future__ import annotations

import io
import json
import pathlib
import subprocess
import sys
import urllib.request
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

from myagent.errors import ToolFailed  # noqa: E402
from myagent.tools import apps as apps_mod  # noqa: E402
from myagent.tools.apps import WindowsLauncher  # noqa: E402
from myagent.tools.window_manager import WindowManager  # noqa: E402


class FakeApi:
    """Minimal user32 stand-in (mirrors test_v13_12_window_manager.FakeApi)."""

    def __init__(self, windows, fg=0, allow_fg=True):
        self.windows = [dict(w) for w in windows]
        self.fg = fg
        self.allow_fg = allow_fg

    def enum_windows(self):
        return [dict(w) for w in self.windows]

    def get_foreground(self):
        return self.fg

    def is_window(self, h):
        return any(w["hwnd"] == h for w in self.windows)

    def show_window(self, h, cmd):
        for w in self.windows:
            if w["hwnd"] == h:
                w["iconic"] = False

    def set_foreground(self, h):
        if self.allow_fg and self.is_window(h):
            self.fg = h
            return True
        return False

    def get_window_rect(self, h):
        return (0, 0, 1024, 768)

    def bring_to_top(self, h):
        return self.is_window(h)

    def switch_to(self, h):
        if self.allow_fg and self.is_window(h):
            self.fg = h


def _win(hwnd, pid, title, cls="", visible=True, iconic=False):
    return {"hwnd": hwnd, "pid": pid, "title": title, "class": cls,
            "visible": visible, "iconic": iconic}


# ── 1) find_window class-only mode ──────────────────────────────────────────

def test_find_window_class_only_matches_browser_window_not_lookalike():
    api = FakeApi([
        _win(10, 4242, "youtube notes - chrome.txt", cls="Notepad"),
        _win(20, 5555, "Some Video - YouTube - Google Chrome", cls="Chrome_WidgetWin_1"),
    ])
    wm = WindowManager(api=api)
    found = wm.find_window(None, "", prefer_classes=WindowsLauncher.BROWSER_CLASSES,
                           title_suffixes=WindowsLauncher.BROWSER_SUFFIXES)
    assert found is not None and found["hwnd"] == 20


def test_find_window_empty_token_without_classes_matches_nothing():
    api = FakeApi([_win(20, 5555, "Video - Google Chrome", cls="Chrome_WidgetWin_1")])
    wm = WindowManager(api=api)
    assert wm.find_window(None, "") is None
    assert wm.find_window(None, None) is None


# ── 2) start_uri: Chrome-first ──────────────────────────────────────────────

class _FakeProc:
    def __init__(self, pid=777):
        self.pid = pid


def _stub_activation(wl, results):
    """activate_window stub: pops one canned verdict per call, records args."""
    calls = []

    def fake(pid, token, timeout=1.5, hints=None, exclude_hwnds=None):
        calls.append({"pid": pid, "token": token, "hints": hints})
        return results.pop(0)

    wl.activate_window = fake
    return calls


def test_start_uri_uses_chrome_never_system_default(monkeypatch):
    popen_calls = []
    monkeypatch.setattr(apps_mod, "installed_path", lambda spec: r"C:\Fake\chrome.exe")
    monkeypatch.setattr(subprocess, "Popen",
                        lambda args, shell=False: popen_calls.append((args, shell)) or _FakeProc())
    startfile_calls = []
    monkeypatch.setattr("os.startfile", lambda uri: startfile_calls.append(uri), raising=False)
    wl = WindowsLauncher()
    calls = _stub_activation(wl, [{"window_found": True, "activated_title": "X - Google Chrome",
                                   "foreground": True}])
    out = wl.start_uri("https://www.youtube.com/watch?v=abc123XYZ09")
    assert out["browser"] == "chrome"
    assert out["shell_accepted"] is True
    assert popen_calls == [([r"C:\Fake\chrome.exe", "https://www.youtube.com/watch?v=abc123XYZ09"], False)]
    assert startfile_calls == []
    assert calls[0]["pid"] == 777


def test_start_uri_falls_back_to_shell_only_when_chrome_absent(monkeypatch):
    def _missing(spec):
        raise ToolFailed("application not installed here")
    monkeypatch.setattr(apps_mod, "installed_path", _missing)
    startfile_calls = []
    monkeypatch.setattr("os.startfile", lambda uri: startfile_calls.append(uri), raising=False)
    wl = WindowsLauncher()
    _stub_activation(wl, [{"window_found": True, "activated_title": "X - Microsoft Edge",
                           "foreground": True}])
    out = wl.start_uri("https://example.com/page")
    assert out["browser"] == "system-default"
    assert startfile_calls == ["https://example.com/page"]


def test_start_uri_activation_falls_back_to_browser_class(monkeypatch):
    """Title token unsettled (page loading) → class-only browser activation."""
    monkeypatch.setattr(apps_mod, "installed_path", lambda spec: r"C:\Fake\chrome.exe")
    monkeypatch.setattr(subprocess, "Popen", lambda args, shell=False: _FakeProc())
    monkeypatch.setattr("os.startfile", lambda uri: None, raising=False)
    wl = WindowsLauncher()
    calls = _stub_activation(wl, [
        {"window_found": False},
        {"window_found": True, "activated_title": "Video - YouTube - Google Chrome",
         "foreground": True},
    ])
    out = wl.start_uri("https://www.youtube.com/results?search_query=x")
    assert len(calls) == 2
    assert calls[1]["token"] == ""
    assert calls[1]["hints"]["prefer_classes"] == WindowsLauncher.BROWSER_CLASSES
    assert out["activation"]["activation_fallback"] == "browser-class"
    assert out["activated_window"] == "Video - YouTube - Google Chrome"


# ── 3) play_youtube: direct top-result resolution ───────────────────────────

_RESULTS_HTML = (
    '<html><body>'
    '<a href="/watch?v=dQw4w9WgXcQ&amp;pp=ygUKc29uZw%3D%3D">x</a>'
    '"title":{"runs":[{"text":"Never Gonna Give You Up (Official Video)"}]}'
    '</body></html>'
).encode("utf-8")


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeLauncher:
    def __init__(self):
        self.opened = []

    def start_uri(self, url):
        self.opened.append(url)
        return {"uri": url, "shell_accepted": True, "browser": "chrome"}


class _ExplodingResearcher:
    def search_web(self, *a, **kw):  # pragma: no cover - must not be called
        raise AssertionError("researcher must not run when direct resolve succeeds")


def test_play_youtube_resolves_top_hit_directly(monkeypatch):
    from myagent.tools.media import MediaLauncher
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResponse(_RESULTS_HTML))
    launcher = _FakeLauncher()
    out = MediaLauncher(researcher=_ExplodingResearcher(), launcher=launcher).play_youtube(
        "never gonna give you up")
    assert out["found_video"] is True
    assert out["resolved_directly"] is True
    assert out["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert out["title"] == "Never Gonna Give You Up (Official Video)"
    assert launcher.opened == [out["url"]]


def test_play_youtube_falls_back_honestly_when_direct_fails(monkeypatch):
    from myagent.tools.media import MediaLauncher

    def _boom(req, timeout=None):
        raise urllib.error.URLError("no network in test")
    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    class EmptyResearcher:
        def search_web(self, q, max_results=8):
            return {"rows": []}

    launcher = _FakeLauncher()
    out = MediaLauncher(researcher=EmptyResearcher(), launcher=launcher).play_youtube("obscure song")
    assert out["found_video"] is False  # honest: results page, user picks
    assert out["resolved_directly"] is False
    assert out["url"].startswith("https://www.youtube.com/results?search_query=")
    assert out["error_note"]


def test_play_youtube_index_two_skips_direct_resolution(monkeypatch):
    from myagent.tools.media import MediaLauncher

    def _forbidden(req, timeout=None):  # pragma: no cover - must not be called
        raise AssertionError("direct resolve must be skipped for index=2")
    monkeypatch.setattr(urllib.request, "urlopen", _forbidden)

    class TwoRows:
        def search_web(self, q, max_results=8):
            return {"rows": [
                {"url": "https://www.youtube.com/watch?v=AAAAAAAAAAA", "title": "First"},
                {"url": "https://www.youtube.com/watch?v=BBBBBBBBBBB", "title": "Second"},
            ]}

    launcher = _FakeLauncher()
    out = MediaLauncher(researcher=TwoRows(), launcher=launcher).play_youtube("song", index=2)
    assert out["found_video"] is True
    assert out["resolved_directly"] is False
    assert out["url"] == "https://www.youtube.com/watch?v=BBBBBBBBBBB"
    assert out["played_index"] == 2
