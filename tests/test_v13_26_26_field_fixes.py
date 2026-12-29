"""v13.26.26 — field report fixes (2026-12-29, HP v13.26.25):

1. close_window on "current window" failed in 71 ms with "Windows would not
   send the close to 'current window'". Root cause: while the user speaks,
   the FOREGROUND window is AURA's own (mic pill / overlay), and
   `_resolve_target_window` returned that HWND untouched — WM_CLOSE posted
   to ourselves. Resolution must skip our own windows (like find_window's
   `_is_own` guard) and take the first non-own window in z-order.

2. "Chrome double click korte pare na" — no double-click verb existed; two
   screen_clicks seconds apart are two singles. `double_click` = one vision
   locate + two rapid presses at the same point.

3. "Chrome e new tab khulte pare na" — no new-tab verb existed (browser_key
   had no new_tab action). `new_browser_tab` mirrors `_close_browser_tab`:
   verified focus + Ctrl+T + UIA tab-count read-back.

4. The permanent teal screen border in every screenshot: the outline is now
   transient — opacity 0 while quiet, lit only while an action runs.
"""
import json
import os
from pathlib import Path

import pytest

from myagent.tools import executor as ex_mod
from myagent.tools.executor import (
    TOOLS,
    _PC_CONTROL_VERBS,
    _double_click,
    _new_browser_tab,
    _resolve_target_window,
)
from myagent.tools.window_manager import WindowManager

ROOT = Path(__file__).resolve().parents[1]


# ── 1. current-window resolution skips AURA's own windows ──────────────────

class _FakeApi:
    def __init__(self, fg, windows):
        self._fg = fg
        self._windows = windows

    def get_foreground(self):
        return self._fg

    def enum_windows(self):
        return list(self._windows)


def _mgr(fg, windows):
    return WindowManager(api=_FakeApi(fg, windows))


OWN = {"hwnd": 111, "pid": 999, "title": "AURA", "cls_name": "TauriWindow"}
CHROME = {"hwnd": 222, "pid": 555, "title": "YouTube - Google Chrome",
          "cls_name": "Chrome_WidgetWin_1"}
NOTEPAD = {"hwnd": 333, "pid": 556, "title": "notes.txt - Notepad",
           "cls_name": "Notepad"}


def test_current_window_skips_own_foreground():
    # The field case: foreground IS AURA (title guard) → take Chrome, the
    # first non-own window in z-order.
    got = _resolve_target_window(_mgr(111, [OWN, CHROME, NOTEPAD]),
                                 "current window")
    assert got == (222, CHROME["title"])


def test_current_window_keeps_non_own_foreground():
    got = _resolve_target_window(_mgr(333, [OWN, CHROME, NOTEPAD]),
                                 "current window")
    assert got == (333, NOTEPAD["title"])


def test_current_window_skips_own_by_pid():
    mgr = WindowManager(api=_FakeApi(111, [OWN, CHROME]), own_pid=999)
    got = _resolve_target_window(mgr, "current window")
    assert got == (222, CHROME["title"])


def test_current_window_only_own_windows_returns_none():
    assert _resolve_target_window(_mgr(111, [OWN]), "current window") is None


# ── 2. double_click: one locate, two rapid presses ─────────────────────────

class _RecordingPointer:
    """Minimal backend: only click_abs (no double_click_abs)."""

    def __init__(self):
        self.presses = []

    def click_abs(self, x, y):
        self.presses.append((x, y))
        return {"x": x, "y": y, "source": "fake"}

    def type_text(self, text):
        return {"chars": len(text), "source": "fake"}


class _DoublePointer(_RecordingPointer):
    def double_click_abs(self, x, y):
        self.presses.append((x, y, "double"))
        return {"x": x, "y": y, "clicks": 2, "source": "fake-double"}


def _vc_with_pointer(pointer):
    from myagent.tools.vision_control import VisionControl

    vc = VisionControl(pointer=pointer)
    vc.locate = lambda target: {  # noqa: ARG005 — test double
        "found": True, "x": 300, "y": 200, "label": "report.pdf",
        "method": "fake", "target": target, "width": 1920, "height": 1080,
        "origin": [0, 0], "attempts": ["fake"],
    }
    return vc


def test_double_click_target_presses_twice_at_same_point():
    pointer = _RecordingPointer()
    vc = _vc_with_pointer(pointer)
    out = vc.double_click_target("report.pdf")
    assert out["clicked"] is True and out["double"] is True
    assert pointer.presses == [(300, 200), (300, 200)]  # two rapid, same point


def test_double_click_target_uses_native_double_when_available():
    pointer = _DoublePointer()
    vc = _vc_with_pointer(pointer)
    out = vc.double_click_target("report.pdf")
    assert pointer.presses == [(300, 200, "double")]
    assert out["source"] == "fake-double"


def test_double_click_target_not_found_is_loud():
    from myagent.errors import ToolFailed

    vc = _vc_with_pointer(_RecordingPointer())
    vc.locate = lambda target: {"found": False, "target": target}  # noqa: ARG005
    with pytest.raises(ToolFailed):
        vc.double_click_target("ghost button")


def test_double_click_executor_delegates_to_vision_control():
    class _FakeVC:
        def __init__(self):
            self.seen = None

        def double_click_target(self, target):
            self.seen = target
            return {"clicked": True, "double": True, "target": target,
                    "x": 1, "y": 2, "label": target}

    fake = _FakeVC()
    orig = ex_mod._require_vision_control
    ex_mod._require_vision_control = lambda ex: fake  # noqa: ARG005
    try:
        out = _double_click(object(), {"target": "Chrome icon"})
    finally:
        ex_mod._require_vision_control = orig
    assert fake.seen == "Chrome icon"
    assert out["double"] is True


# ── 3. new_browser_tab: focus + Ctrl+T + read-back ──────────────────────────

class _FakeInputs:
    def __init__(self):
        self.focused = None
        self.keys = []

    def focus(self, window):
        self.focused = window
        return {"focused": True, "window": window}

    def type_keys(self, window, keys):
        self.keys.append((window, keys))
        return {"sent": True, "keys": keys}


class _FakeUia:
    def __init__(self, counts):
        self._counts = list(counts)

    def list_tabs(self, window):
        n = self._counts.pop(0) if self._counts else 0
        return {"tabs": [f"tab {i}" for i in range(n)]}


class _FakeEx:
    def __init__(self, counts):
        self.inputs = _FakeInputs()
        self.uia = _FakeUia(counts)


@pytest.fixture
def chrome_open(monkeypatch):
    monkeypatch.setattr(
        WindowManager, "enumerate_windows",
        lambda self: [{"hwnd": 222, "pid": 555, "title": CHROME["title"],
                       "cls_name": CHROME["cls_name"]}])


def test_new_browser_tab_sends_ctrl_t_and_reads_back(chrome_open):
    ex = _FakeEx([3, 4])  # tabs before=3, after=4
    out = _new_browser_tab(ex, {})
    assert out["keys_sent"] == "^{t}"
    assert out["opened"] is True
    assert out["tabs_before"] == 3 and out["tabs_after"] == 4
    assert ex.inputs.focused == CHROME["title"]
    assert ex.inputs.keys == [(CHROME["title"], "^{t}")]


def test_new_browser_tab_no_browser_is_loud(monkeypatch):
    from myagent.errors import ToolFailed

    monkeypatch.setattr(WindowManager, "enumerate_windows", lambda self: [])
    with pytest.raises(ToolFailed):
        _new_browser_tab(_FakeEx([0, 1]), {})


# ── 4. contract + registry + overlay source pins ────────────────────────────

def test_contract_has_both_new_verbs_as_allow():
    schema = json.loads((ROOT / "contracts" / "tools.schema.json").read_text(
        encoding="utf-8"))
    verbs = schema["x-verbs"]
    assert len(verbs) == 85
    for name in ("double_click", "new_browser_tab"):
        assert verbs[name]["verdict"] == "ALLOW", name
        assert verbs[name]["riskClass"] == "R2", name
    assert verbs["double_click"]["argsSchema"]["required"] == ["target"]
    assert "double_click" in schema["properties"]["verb"]["enum"]
    assert "new_browser_tab" in schema["properties"]["verb"]["enum"]


def test_executor_registers_both_verbs_behind_pc_gate():
    assert TOOLS["double_click"] is _double_click
    assert TOOLS["new_browser_tab"] is _new_browser_tab
    assert "double_click" in _PC_CONTROL_VERBS
    assert "new_browser_tab" in _PC_CONTROL_VERBS


def test_tool_registry_lists_both_new_verbs():
    registry = json.loads((ROOT / "apps/desktop/src/lib/tool-registry.json")
                          .read_text(encoding="utf-8"))
    names = {entry["verb"] for entry in registry}
    assert {"double_click", "new_browser_tab"} <= names


def test_overlay_outline_is_transient_in_source():
    tsx = (ROOT / "apps/desktop/src/bridge/PcOverlay.tsx").read_text(
        encoding="utf-8")
    assert "pcov-outline--on" in tsx
    assert "setActive(true)" in tsx  # lit by actions, not permanently
    css = (ROOT / "apps/desktop/src/gen1/styles.css").read_text(
        encoding="utf-8")
    assert ".pcov-outline--on{opacity:1" in css
    outline_rule = css.split(".pcov-outline{")[1].split("}")[0]
    assert "opacity:0" in outline_rule  # quiet = invisible by default


@pytest.mark.skipif(os.name != "nt", reason="Windows-only pin")
def test_windows_pointer_has_native_double_click():  # pragma: no cover - nt only
    from myagent.tools.vision_control import WindowsPointerBackend

    assert callable(WindowsPointerBackend.double_click_abs)
