"""v13.25.13 — field-fix pins (user report on v13.25.12 hardware run):

1. Foreground activation: Windows' foreground lock refuses the plain
   SwitchToThisWindow/SetForegroundWindow sequence from this background
   sidecar. WindowManager now makes ONE bounded AttachThreadInput-assisted
   attempt afterwards — still verified by GetForegroundWindow, still
   honest when refused (fake-backed tests below).
2. Activation budgets: launch paths poll up to 8s (cold Chrome on the HP
   takes longer than the old 1.5-3s to put a window up).
3. Tab close / minimize / maximize: windows_input focus is now VERIFIED
   (keys can no longer land in AURA's own window while evidence claims
   success); close_browser_tab evidence matches its verifier shape
   (the old ("closed","tab_id") shape never matched the v13.17 handler);
   set_window_state falls back to browser window CLASS when the wording
   ("Chrome browser") appears in no title.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.orchestration.verifier import Verifier  # noqa: E402
from myagent.tools import executor as ex_mod  # noqa: E402
from myagent.tools.window_manager import WindowManager  # noqa: E402

WIN = {"hwnd": 42, "pid": 7, "title": "Notepad - untitled",
       "class": "Notepad", "visible": True, "iconic": False}


class _RefusingApi:
    """Foreground lock in fake form: every plain call is refused."""

    def __init__(self):
        self.fg = 0
        self.assisted_calls = 0

    def enum_windows(self):
        return [dict(WIN)]

    def switch_to(self, hwnd):
        pass                              # refused: fg never moves

    def set_foreground(self, hwnd):
        return False

    def bring_to_top(self, hwnd):
        return False

    def get_foreground(self):
        return self.fg

    def is_window(self, hwnd):
        return True

    def show_window(self, hwnd, cmd):
        pass


class _AssistedApi(_RefusingApi):
    def foreground_assisted(self, hwnd):
        self.assisted_calls += 1
        self.fg = hwnd
        return True


def test_assisted_attempt_foregrounds_when_plain_sequence_refused():
    api = _AssistedApi()
    res = WindowManager(api=api).activate(pid=7, token="Notepad", timeout=1.0, retries=0)
    assert res["success"] is True and res["foreground"] is True
    assert api.assisted_calls == 1
    stages = {s["stage"]: s["ok"] for s in res["stages"]}
    assert stages.get("foreground_activation_assisted") is True


def test_activation_stays_honest_when_even_assisted_is_refused():
    api = _RefusingApi()                  # no foreground_assisted at all
    res = WindowManager(api=api).activate(pid=7, token="Notepad", timeout=1.0, retries=0)
    assert res["success"] is False and res["foreground"] is False
    assert "foreground_activation_assisted" not in {s["stage"] for s in res["stages"]}


def test_close_browser_tab_evidence_verifies_ok():
    data = {"window": "Chrome", "tab": "current", "keys_sent": "^{w}",
            "selected_first": False, "tab_still_listed": None,
            "tabs_before": 3, "tabs_after": 2,
            "note": "Ctrl+W sent to your Chrome (system browser)"}
    r = Verifier().verify({"ok": True, "verified": True, "verb": "close_browser_tab",
                           "data": data, "ms": 1})
    assert r.status == "ok"
    # the pre-v13.25.13 stale shape no longer verifies (it never matched
    # the handler — every real tab close used to read "uncertain")
    stale = Verifier().verify({"ok": True, "verified": True, "verb": "close_browser_tab",
                               "data": {"closed": True, "tab_id": "t1"}, "ms": 1})
    assert stale.status == "uncertain"


def test_close_browser_tab_handler_reports_tab_counts(monkeypatch):
    ex = ex_mod.Executor()
    monkeypatch.setattr(ex_mod, "_windows_named", lambda _e, _n: ["Chrome window"])

    class _Inputs:
        def __init__(self):
            self.calls = []

        def focus(self, w):
            self.calls.append(("focus", w))
            return {"window": w, "focused": True}

        def type_keys(self, w, keys):
            self.calls.append(("keys", w, keys))
            return {"window": w, "keys": keys, "sent": True, "characters": len(keys)}

    class _Uia:
        def __init__(self):
            self.reads = 0

        def list_tabs(self, _w):
            self.reads += 1
            # before: 3 tabs; after Ctrl+W: 2 (UIA after the keypress)
            return {"Chrome": ["a", "b", "c"][: 4 - self.reads]} if self.reads < 3 else {"Chrome": ["a", "b"]}

    ex.inputs, ex.uia = _Inputs(), _Uia()
    out = ex_mod._close_browser_tab(ex, {"tab": "current"})
    assert out["keys_sent"] == "^{w}"
    assert out["tabs_before"] == 3 and out["tabs_after"] == 2
    assert ("focus", "Chrome window") in ex.inputs.calls     # focus verified BEFORE keys


def test_set_window_state_browser_class_fallback(monkeypatch):
    class _Api:
        def __init__(self):
            self.state = "normal"

        def window_state(self, hwnd):
            return self.state

        def show_window(self, hwnd, cmd):
            self.state = {6: "minimized", 3: "maximized", 9: "normal"}.get(cmd, self.state)

    class _Mgr:
        api = _Api()

        def find_window(self, token=None, prefer_classes=None):
            if token:        # "Chrome browser" appears in NO window title
                return None
            return {"hwnd": 9, "pid": 5, "title": "YouTube - Google Chrome",
                    "class": "Chrome_WidgetWin_1", "visible": True, "iconic": False}

        def _require(self):
            return self.api

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _Mgr)
    ex = ex_mod.Executor()
    out = ex_mod._set_window_state(ex, {"window": "Chrome browser", "state": "minimized"})
    assert out["applied"] is True and out["state_after"] == "minimized"
    assert out["window"] == "YouTube - Google Chrome"   # the class-matched window


def test_set_window_state_still_loud_for_unknown_non_browser(monkeypatch):
    class _Mgr:
        class api:            # find fails first; the handler still asks for an api
            @staticmethod
            def window_state(hwnd):
                return "normal"

            @staticmethod
            def show_window(hwnd, cmd):
                pass

        def find_window(self, token=None, prefer_classes=None):
            return None

        def _require(self):
            return self.api

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _Mgr)
    ex = ex_mod.Executor()
    try:
        ex_mod._set_window_state(ex, {"window": "Notepad", "state": "minimized"})
        raise AssertionError("expected ToolFailed")
    except ex_mod.ToolFailed as exc:
        assert "no open window matches" in str(exc)
