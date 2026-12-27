"""v7.8 — Windows automation depth: stop the recording early, control playback, move tabs.

Rules pinned here:
- the recorder polls a stop marker between frames and reports the ACTUAL seconds
  and `stopped_early` — never the requested duration after a stop;
- media keys go through the input backend and fail loudly without one;
- closing a managed tab refuses to guess (unknown ref / empty → ToolFailed);
- tab switching sends exactly Ctrl+Tab / Ctrl+Shift+Tab to the named window.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

from myagent.errors import ToolFailed                                    # noqa: E402
from myagent.orchestration.local_intents import local_plan              # noqa: E402
from myagent.tools.executor import Executor, TOOLS                      # noqa: E402
from myagent.tools.screen import ScreenCapture                          # noqa: E402

WORK = pathlib.Path(tempfile.gettempdir()) / "aura_v78"
WORK.mkdir(parents=True, exist_ok=True)


class FakeInputBackend:
    def __init__(self):
        self.media_calls: list[str] = []
        self.keys: list[tuple[str, str]] = []
        self.focused: list[str] = []

    def focus(self, window):
        self.focused.append(window)
        return {"window": window, "focused": True}

    def close(self, window):
        return {"window": window, "closed": True}

    def move(self, window, x, y, width, height):
        return {"window": window}

    def type_keys(self, window, keys):
        self.keys.append((window, keys))
        return {"window": window, "keys": keys}

    def click_at(self, window, x, y):
        return {"window": window}

    def scroll(self, window, x, y, amount):
        return {"window": window}

    def media(self, action):
        self.media_calls.append(action)
        return {"action": action, "sent": True, "source": "fake"}


class FakeTabBackend:
    def __init__(self):
        self.tabs_list = [
            {"tab_id": "t1", "title": "YouTube", "url": "https://youtube.com"},
            {"tab_id": "t2", "title": "Gmail", "url": "https://mail.google.com"},
        ]
        self.closed: list[str] = []

    def open(self, url):
        self.tabs_list.append({"tab_id": "t9", "title": url, "url": url})
        return dict(self.tabs_list[-1])

    def tabs(self):
        return [dict(t) for t in self.tabs_list]

    def read_text(self, tab_id):
        return "page text"

    def close(self, tab_id):
        self.closed.append(tab_id)
        self.tabs_list = [t for t in self.tabs_list if t["tab_id"] != tab_id]


class FakeFrameBackend:
    """Tiny RGB frames; on the 3rd grab it drops the stop marker — like the button."""

    def __init__(self, home: pathlib.Path, stop_after: int = 3):
        self.home = home
        self.calls = 0
        self.stop_after = stop_after

    def grab(self):
        self.calls += 1
        if self.calls == self.stop_after:
            (self.home / "recording.stop").write_text("stop")
        return bytes([10, 20, 30]) * (4 * 4), 4, 4


def test_media_control_uses_the_backend_and_fails_loudly():
    fake = FakeInputBackend()
    ex = Executor(inputs=fake)
    out = TOOLS["media_control"](ex, {"action": "play_pause"})
    assert out["action"] == "play_pause" and out["sent"] is True
    TOOLS["media_control"](ex, {"action": "next"})
    assert fake.media_calls == ["play_pause", "next"]
    try:
        TOOLS["media_control"](Executor(), {"action": "play_pause"})
    except ToolFailed as exc:
        assert "backend" in str(exc)
    else:
        raise AssertionError("no input backend must fail loudly")
    try:
        TOOLS["media_control"](ex, {"action": "explode"})
    except ToolFailed:
        pass
    else:
        raise AssertionError("an unknown action must fail")


def test_close_browser_tab_fails_loudly_without_chrome(monkeypatch):
    # v13.17 (supersedes the v13.14 refusal): close_browser_tab now drives
    # the user's OWN Chrome (select the tab, then Ctrl+W) like
    # switch_browser_tab. With no Chrome window it fails loudly instead of
    # pretending — and the old "no longer has its own browser" refusal is gone.
    from myagent.tools import window_manager as wm_mod
    class NoChrome:
        def enumerate_windows(self):
            return [{"title": "Notepad", "hwnd": 1}]
    monkeypatch.setattr(wm_mod, "WindowManager", NoChrome)
    ex = Executor()
    try:
        TOOLS["close_browser_tab"](ex, {"tab": "Gmail"})
    except ToolFailed as exc:
        assert "no Chrome window is open" in str(exc)
        assert "no longer has its own browser" not in str(exc)
    else:
        raise AssertionError("close_browser_tab must fail honestly, never fake a close")


def test_switch_browser_tab_sends_exactly_the_right_keys():
    fake = FakeInputBackend()
    ex = Executor(inputs=fake)
    out = TOOLS["switch_browser_tab"](ex, {"window": "Chrome", "direction": "next"})
    assert out["keys"] == "^{TAB}" and fake.keys == [("Chrome", "^{TAB}")]
    out = TOOLS["switch_browser_tab"](ex, {"window": "Edge", "direction": "previous"})
    assert out["keys"] == "^+{TAB}"
    try:
        TOOLS["switch_browser_tab"](ex, {"window": "", "direction": "next"})
    except ToolFailed:
        pass
    else:
        raise AssertionError("a missing window must fail")


def test_recording_stops_early_reports_actual_seconds_and_cleans_up():
    home = WORK / "home"
    home.mkdir(parents=True, exist_ok=True)
    cap = ScreenCapture(backend=FakeFrameBackend(home, stop_after=3), home=home)
    out = cap.record_screen(seconds=20)                 # asks for 20 s; the marker stops it
    assert out["stopped_early"] is True
    assert out["seconds"] < 20, out                    # honest elapsed, not the request
    assert pathlib.Path(out["path"]).exists()
    assert not (home / "recording.stop").exists()       # the marker is cleaned up
    out2 = cap.record_screen(seconds=2)                 # no marker this time
    assert "stopped_early" not in out2 and out2["seconds"] == 2


def test_media_and_tab_local_intents():
    plan = local_plan("গান থামাও")
    assert plan is not None and plan.steps[0].verb == "media_control"
    assert plan.steps[0].args == {"action": "play_pause"}
    plan = local_plan("পরের গান")
    assert plan is not None and plan.steps[0].args == {"action": "next"}
    plan = local_plan("আগের গান")
    assert plan is not None and plan.steps[0].args == {"action": "previous"}
    # preserved shapes: a song name stays with the song family; recording stops elsewhere
    plan = local_plan("গান চালাও রূপসাগর")
    assert plan is not None and plan.steps[0].verb == "play_youtube"
    assert local_plan("রেকর্ডিং থামাও") is None or \
        local_plan("রেকর্ডিং থামাও").steps[0].verb != "media_control"
