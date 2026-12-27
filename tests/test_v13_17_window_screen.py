"""v13.17 — screen-control upgrade pins (the user's field report + Tier 1-2 research).

The user reported: "কোন ট্যাপ নিজে থেকে মিনিমাইজ ক্লোজ করতে পারে না
ম্যাক্সিমাইজও করতে পারে না" — tabs/windows could not minimize/close/maximize
by themselves. Root causes found and pinned here:

1. ``set_window_state`` (minimize/maximize/restore) did not exist as a verb —
   new verb, HWND-based via the window manager, state read back from
   Windows (IsIconic/IsZoomed), honest failure when it does not apply.
2. ``close_browser_tab`` still raised the v13.14 refusal ("AURA no longer has
   its own browser tabs") — that reason belonged to AURA's REMOVED browser;
   the user's own Chrome is now driven (select the tab, Ctrl+W) exactly like
   ``switch_browser_tab``.
3. ``close_window`` was a best-effort pygetwindow call with no verification —
   now WM_CLOSE + an is_window poll, and an unsaved-work dialog is reported
   instead of pretending.
4. Click ladder (Tier 1): wait-until-enabled → scroll into view → UIA Invoke
   pattern → physical click. A still-disabled element fails loudly.
5. Set-of-Marks (Tier 2): ``analyze_screen`` now returns a numbered overlay
   drawn from the UIA rects it already collected (OmniParser-style grounding
   aid, no extra model).
6. DPI awareness (Tier 1): ``ensure_dpi_awareness`` puts the sidecar in one
   physical coordinate space so screenshots/UIA/SendInput agree on scaled
   displays; called at server start. Off-Windows it is a safe no-op.
7. AutomationId: ``PywinautoUia.snapshot`` rows carry ``automation_id`` and
   ``find`` falls back to an exact automation_id scan when no title matches
   (Windows-only code path — pinned by the snapshot shape test below).
"""

import ctypes
import json
import os
import sys
import time
import types
from ctypes import wintypes
from pathlib import Path

import pytest

from myagent.errors import ToolFailed
from myagent.tools import executor as ex_mod
from myagent.tools.computer_use import MAX_MARKS, ComputerUse
from myagent.tools.window_manager import (
    Win32Api,
    _configure_user32,
    ensure_dpi_awareness,
)

REPO = Path(__file__).resolve().parent.parent


# ── 1. window_state / close_window at the Win32 layer ──────────────────────
def _bare_api(**fns):
    api = object.__new__(Win32Api)
    api._user32 = types.SimpleNamespace(**fns)
    return api


def test_window_state_reads_windows_own_words():
    assert _bare_api(IsIconic=lambda h: True,
                     IsZoomed=lambda h: False).window_state(7) == "minimized"
    assert _bare_api(IsIconic=lambda h: False,
                     IsZoomed=lambda h: True).window_state(7) == "maximized"
    assert _bare_api(IsIconic=lambda h: False,
                     IsZoomed=lambda h: False).window_state(7) == "normal"

    def boom(h):  # a dead handle / refused call is "unknown", never a guess
        raise OSError("bad handle")
    assert _bare_api(IsIconic=boom, IsZoomed=boom).window_state(7) == "unknown"


def test_close_window_posts_wm_close_only():
    sent = {}

    def post(hwnd, msg, wp, lp):
        sent.update(hwnd=hwnd, msg=msg)
        return 1

    api = _bare_api(PostMessageW=post)
    assert api.close_window(99) is True
    assert getattr(sent["hwnd"], "value", sent["hwnd"]) == 99
    assert sent["msg"] == 0x0010                        # WM_CLOSE, nothing else


def test_user32_signatures_pin_zoomed_and_postmessage():
    names = ("GetForegroundWindow", "EnumWindows", "GetWindowThreadProcessId",
             "GetWindowTextW", "GetClassNameW", "GetWindowTextLengthW",
             "IsWindow", "IsWindowVisible", "IsIconic", "ShowWindow",
             "SetForegroundWindow", "BringWindowToTop", "SwitchToThisWindow",
             "GetWindowRect", "IsZoomed", "PostMessageW")
    u32 = types.SimpleNamespace(**{n: types.SimpleNamespace() for n in names})
    _configure_user32(u32, ctypes)
    assert u32.IsZoomed.argtypes == [wintypes.HWND]
    assert u32.IsZoomed.restype is wintypes.BOOL
    assert u32.PostMessageW.argtypes == [wintypes.HWND, wintypes.UINT,
                                         wintypes.WPARAM, wintypes.LPARAM]
    assert u32.PostMessageW.restype is wintypes.BOOL


@pytest.mark.skipif(os.name == "nt", reason="off-Windows only — on Windows ensure_dpi_awareness sets PerMonitorV2 and returns True")
def test_ensure_dpi_awareness_never_raises_off_windows():
    # On this Linux sandbox there is no windll: a clean False, no exception.
    # (On real Windows it sets PerMonitorV2 at server start — untestable here.)
    assert ensure_dpi_awareness() is False


# ── 2+3. executor-level: set_window_state / close_window / close tab ───────
class FakeApi:
    """Stands in for Win32Api behind the WindowManager in the handlers."""

    def __init__(self):
        self.state = "normal"
        self.alive = True
        self.shown_cmd = None
        self.close_sent = False
        self.refuses_post = False

    def window_state(self, hwnd):
        return self.state

    def show_window(self, hwnd, cmd):
        self.shown_cmd = cmd
        self.state = {6: "minimized", 3: "maximized", 9: "normal"}.get(cmd, self.state)

    def close_window(self, hwnd):
        self.close_sent = True
        if self.refuses_post:
            return False
        self.alive = False      # a healthy app actually dies on WM_CLOSE
        return True

    def is_window(self, hwnd):
        return self.alive


class FakeManager:
    api = None                       # class-level: the test dials the behaviour
    titles = ["Chrome - Google", "Notepad - untitled"]
    found = {"hwnd": 42, "title": "Notepad - untitled"}

    def __init__(self):
        self.api = FakeManager.api

    def enumerate_windows(self):
        return [{"title": t, "hwnd": 100 + i} for i, t in enumerate(self.titles)]

    def find_window(self, token=None):
        return dict(self.found) if self.found.get("title") else None


@pytest.fixture()
def fake_wm(monkeypatch):
    api = FakeApi()
    FakeManager.api = api
    FakeManager.found = {"hwnd": 42, "title": "Notepad - untitled"}
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", FakeManager)
    monkeypatch.setattr(time, "sleep", lambda *_a: None)   # polls run instantly
    return api


def test_set_window_state_minimize_maximize_restore(fake_wm):
    ex = ex_mod.Executor()
    out = ex_mod._set_window_state(ex, {"window": "Notepad", "state": "minimized"})
    assert fake_wm.shown_cmd == 6                        # SW_MINIMIZE
    assert out["state_after"] == "minimized" and out["applied"] is True
    assert out["state_before"] == "normal"

    out = ex_mod._set_window_state(ex, {"window": "Notepad", "state": "maximized"})
    assert fake_wm.shown_cmd == 3                        # SW_MAXIMIZE
    assert out["state_after"] == "maximized"

    out = ex_mod._set_window_state(ex, {"window": "Notepad", "state": "restored"})
    assert fake_wm.shown_cmd == 9                        # SW_RESTORE
    assert out["state_after"] == "normal"


def test_set_window_state_fails_loudly(fake_wm, monkeypatch):
    class StubbornApi(FakeApi):                          # Windows refuses to move it
        def show_window(self, hwnd, cmd):
            self.shown_cmd = cmd                         # …but the state never changes
    FakeManager.api = StubbornApi()
    ex = ex_mod.Executor()
    with pytest.raises(ToolFailed, match="still normal"):
        ex_mod._set_window_state(ex, {"window": "Notepad", "state": "minimized"})

    FakeManager.found = {"hwnd": 0, "title": ""}         # no such window at all
    with pytest.raises(ToolFailed, match="no open window matches"):
        ex_mod._set_window_state(ex, {"window": "Notepad", "state": "minimized"})


def test_close_window_verified_by_handle(fake_wm):
    ex = ex_mod.Executor()
    ex_mod._close_window(ex, {"window": "Notepad"})      # api.is_window flips below
    assert fake_wm.close_sent is True


def test_close_window_unsaved_work_is_reported_not_forced(fake_wm):
    fake_wm.alive = True                                 # app kept the window (dialog)
    fake_wm.is_window = lambda hwnd: True                # …and it never dies
    ex = ex_mod.Executor()
    with pytest.raises(ToolFailed, match="did not close"):
        ex_mod._close_window(ex, {"window": "Notepad"})


class FakeInputs:
    def __init__(self):
        self.calls = []

    def focus(self, window):
        self.calls.append(("focus", window))
        return {"window": window}

    def type_keys(self, window, keys):
        self.calls.append(("keys", window, keys))
        return {"window": window, "keys": keys}


class FakeTabUia:
    def __init__(self, titles):
        self.titles = titles                             # remaining after "close"

    def list_tabs(self, window=None):
        return {window or "Chrome": list(self.titles)}


def _browser_ex(monkeypatch, api, remaining):
    FakeManager.api = api
    FakeManager.titles = ["Chrome - Google Search"]
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", FakeManager)
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    ex = ex_mod.Executor()
    ex.inputs = FakeInputs()
    ex.uia = FakeTabUia(remaining)
    return ex


def test_close_browser_tab_current_sends_ctrl_w(fake_wm, monkeypatch):
    ex = _browser_ex(monkeypatch, FakeApi(), ["Another tab"])
    out = ex_mod._close_browser_tab(ex, {"tab": "current"})
    assert out["keys_sent"] == "^{w}"
    assert ("keys", "Chrome - Google Search", "^{w}") in ex.inputs.calls
    assert out["selected_first"] is False                # no blind tab hunting


def test_close_browser_tab_named_selects_first_then_ctrl_w(fake_wm, monkeypatch):
    ex = _browser_ex(monkeypatch, FakeApi(), ["Another tab"])
    clicked = []
    ex.cue = types.SimpleNamespace(
        click=lambda name, window: clicked.append((name, window)) or {"clicked": True})
    out = ex_mod._close_browser_tab(ex, {"tab": "Song - YouTube"})
    assert clicked == [("Song - YouTube", "Chrome - Google Search")]
    assert out["tab_still_listed"] is False              # read-back: gone
    assert out["selected_first"] is True


def test_close_browser_tab_no_chrome_fails_loudly(fake_wm, monkeypatch):
    FakeManager.titles = ["Notepad"]
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", FakeManager)
    ex = ex_mod.Executor()
    ex.inputs = FakeInputs()
    with pytest.raises(ToolFailed, match="no Chrome window is open"):
        ex_mod._close_browser_tab(ex, {"tab": "current"})


# ── 4. pattern-first click ladder ──────────────────────────────────────────
class LiveEl:
    def __init__(self, enabled_seq=(True,)):
        self._seq = list(enabled_seq)
        self.invoked = False
        self.scrolled = False

    def is_enabled(self):
        return self._seq.pop(0) if len(self._seq) > 1 else self._seq[0]

    def scroll_into_view(self):
        self.scrolled = True

    def invoke(self):
        self.invoked = True


class FakeUiaLive:
    def __init__(self, live):
        self.live = live
        self.invoked_via_facade = False

    def find(self, window, name, control_type=None):
        return self.live

    def invoke(self, element):
        self.invoked_via_facade = True
        element.invoke()


class FakePointer:
    def __init__(self):
        self.clicks = []

    def click_abs(self, x, y):
        self.clicks.append((x, y))


def _cue(live):
    cue = ComputerUse(uia=FakeUiaLive(live), pointer=FakePointer())
    return cue


HIT = {"found": True, "rect": [10, 20, 110, 60], "label": "OK", "window": "App"}


def test_click_ladder_prefers_invoke_over_physical(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    live = LiveEl()
    cue = _cue(live)
    via = cue._uia_act("OK", HIT)
    assert via == "invoke"
    assert live.scrolled is True and live.invoked is True
    assert cue.pointer.clicks == []                      # no physical click needed


def test_click_ladder_waits_for_enabled_then_invokes(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    live = LiveEl(enabled_seq=(False, False, True))      # becomes ready mid-poll
    cue = _cue(live)
    assert cue._uia_act("OK", HIT) == "invoke"


def test_click_ladder_disabled_element_fails_loudly(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    live = LiveEl(enabled_seq=(False,))                  # never enables
    cue = _cue(live)
    with pytest.raises(ToolFailed, match="still disabled"):
        cue._uia_act("OK", HIT)
    assert cue.pointer.clicks == []                      # never blind-clicked


def test_click_ladder_physical_fallback_for_thin_wrappers(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    bare = types.SimpleNamespace()                       # no patterns at all
    cue = _cue(bare)
    via = cue._uia_act("OK", HIT)
    assert via == "physical"
    assert cue.pointer.clicks == [(60, 40)]              # rect centre, as before


# ── 5. Set-of-Marks overlay ────────────────────────────────────────────────
class FakeFrames:
    def __init__(self, path):
        self.path = path

    def take_screenshot(self):
        return {"path": self.path}


class FakeUiaSnap:
    def __init__(self, elements):
        self.elements = elements

    def snapshot(self, title):
        return list(self.elements)


def _element(name, rect):
    return {"name": name, "control_type": "Button", "rect": rect,
            "enabled": True, "automation_id": "id-" + name}


def test_analyze_returns_numbered_marks(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    shot = tmp_path / "screen.png"
    Image.new("RGB", (800, 600), (255, 255, 255)).save(shot)
    els = [_element("Save", [10, 10, 110, 50]), _element("Close", [700, 10, 780, 50])]
    cue = ComputerUse(frames=FakeFrames(str(shot)), uia=FakeUiaSnap(els))
    out = cue.analyze("App")
    assert [m["index"] for m in out["marks"]] == [1, 2]
    assert out["marks"][0]["name"] == "Save"
    assert out["marks_truncated"] is False
    assert Path(out["marked_screenshot"]).exists()


def test_analyze_marks_are_capped(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    shot = tmp_path / "screen.png"
    Image.new("RGB", (800, 600), (255, 255, 255)).save(shot)
    els = [_element(f"E{i}", [i, i, i + 5, i + 5]) for i in range(MAX_MARKS + 10)]
    cue = ComputerUse(frames=FakeFrames(str(shot)), uia=FakeUiaSnap(els))
    out = cue.analyze("App")
    assert len(out["marks"]) == MAX_MARKS
    assert out["marks_truncated"] is True


def test_analyze_marks_failure_never_breaks_the_result(tmp_path):
    # A screenshot path that does not exist: marks degrade to empty, the
    # OCR/UIA result still returns (marks are an aid, never a precondition).
    cue = ComputerUse(frames=FakeFrames(str(tmp_path / "missing.png")),
                      uia=FakeUiaSnap([_element("Save", [0, 0, 9, 9])]))
    out = cue.analyze("App")
    assert out["marked_screenshot"] is None and out["marks"] == []
    assert out["elements_count"] == 1


# ── 6. contract surface ────────────────────────────────────────────────────
def test_set_window_state_is_wired_everywhere():
    assert "set_window_state" in ex_mod.TOOLS
    schema = json.loads((REPO / "contracts" / "tools.schema.json").read_text(encoding="utf-8"))
    props = schema["$defs"]["set_window_state"] if "$defs" in schema else None
    if props is None:                                    # tolerate either layout
        text = (REPO / "contracts" / "tools.schema.json").read_text(encoding="utf-8")
        assert '"set_window_state"' in text
    else:
        assert set(props["required"]) == {"window", "state"}
    assert '"set_window_state"' in (REPO / "contracts" / "voice_tools.json").read_text(encoding="utf-8")
    registry = (REPO / "contracts" / "tool_registry.json").read_text(encoding="utf-8")
    assert '"verb": "set_window_state"' in registry


def test_snapshot_rows_carry_automation_id():
    # The Windows scan (PywinautoUia.snapshot) is # pragma: no cover off
    # Windows; pin the passthrough contract here: analyze must keep the
    # backend's automation_id on every element row it returns.
    els = [_element("Save", [1, 2, 3, 4])]
    cue = ComputerUse(uia=FakeUiaSnap(els))
    out = cue.analyze("App")
    assert out["elements"][0]["automation_id"] == "id-Save"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
