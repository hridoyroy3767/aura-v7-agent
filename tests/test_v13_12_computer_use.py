"""v13.12 — the Computer Use Engine (the user's spec, 2026-12-24).

Five verbs — capture_screen, analyze_screen, find_ui_element, click_ui_element,
verify_action — one honest loop: see → understand → act → re-check, with the
verify reason naming the cause so the planner can retry. The real Windows
backends are injected; these tests drive fakes and assert the failure modes
never fabricate a screen result.
"""
from __future__ import annotations

import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ── fakes (every backend injected — the house style) ────────────────────────
class FakeFrames:
    def __init__(self, tmp: pathlib.Path, png: bytes = b"\x89PNG\r\n\x1a\nfake"):
        self.path = tmp / "shot.png"
        self.path.write_bytes(png)

    def take_screenshot(self) -> dict:
        return {"path": str(self.path), "width": 1, "height": 1, "bytes": self.path.stat().st_size}


class FakeOcr:
    def __init__(self, text: str = "Welcome back, STONIC"):
        self.text = text
        self.calls = 0

    def read(self, png: bytes) -> str:
        self.calls += 1
        return self.text


class _El:
    def __init__(self, name: str, rect, ctype: str = "Button"):
        self.name = name
        self.rect = rect
        self.control_type = ctype


class FakeUia:
    def __init__(self, elements: dict[str, _El] | None = None):
        self.elements = elements or {}
        self.snapshot_calls = 0

    def find(self, window_title: str, name: str, control_type: str | None):
        el = self.elements.get(name)
        if el is None:
            raise LookupError(f"no element named {name!r}")
        return el

    def snapshot(self, window_title: str) -> list[dict]:
        self.snapshot_calls += 1
        return [{"name": e.name, "control_type": e.control_type,
                 "rect": list(e.rect), "enabled": True}
                for e in self.elements.values()]


class FakePointer:
    def __init__(self):
        self.clicks: list[tuple[int, int]] = []

    def click_abs(self, x: int, y: int) -> None:
        self.clicks.append((int(x), int(y)))


def _cue(tmp_path, *, ocr=None, uia=None, vision_fallback=None, png=b"png"):
    from runtime.myagent.tools.computer_use import ComputerUse
    return ComputerUse(
        frames=FakeFrames(tmp_path, png),
        ocr=ocr,
        uia=uia,
        pointer=FakePointer(),
        foreground=lambda: "Notepad",
        vision_fallback=vision_fallback,
    )


# ── 1. capture ──────────────────────────────────────────────────────────────
def test_capture_screen_writes_a_real_file(tmp_path):
    cue = _cue(tmp_path)
    out = cue.capture()
    assert out["captured"] is True and pathlib.Path(out["path"]).is_file()


def test_capture_without_backend_is_an_honest_failure():
    from runtime.myagent.errors import ToolFailed
    from runtime.myagent.tools.computer_use import ComputerUse
    with pytest.raises(ToolFailed, match="not installed"):
        ComputerUse(frames=None).capture()


# ── 2. analyze (local OCR + UIA) ────────────────────────────────────────────
def test_analyze_returns_text_and_elements_and_which_channels_ran(tmp_path):
    uia = FakeUia({"Save": _El("Save", (10, 20, 110, 60))})
    cue = _cue(tmp_path, ocr=FakeOcr("File  Edit  Save"), uia=uia)
    out = cue.analyze()
    assert out["window"] == "Notepad"          # foreground default, honest label
    assert "File" in out["text"] and out["ocr_checked"] is True
    assert out["elements"][0]["name"] == "Save"
    assert out["uia_checked"] is True and out["elements_count"] == 1
    assert "local" in out["trust"]             # nothing left the machine
    assert uia.snapshot_calls == 1


def test_analyze_without_any_backend_fails_loudly(tmp_path):
    from runtime.myagent.errors import ToolFailed
    cue = _cue(tmp_path, ocr=None, uia=None)
    with pytest.raises(ToolFailed, match="neither is available"):
        cue.analyze()


def test_analyze_degrades_to_ocr_when_uia_missing(tmp_path):
    cue = _cue(tmp_path, ocr=FakeOcr("hello"), uia=None)
    out = cue.analyze()
    assert out["ocr_checked"] is True and out["uia_checked"] is False
    assert out["elements"] == []                # honest gap, not a fabricated tree


# ── 3. find ─────────────────────────────────────────────────────────────────
def test_find_returns_the_real_rect(tmp_path):
    uia = FakeUia({"Submit": _El("Submit", (100, 200, 300, 260))})
    cue = _cue(tmp_path, uia=uia)
    out = cue.find("Submit")
    assert out["found"] is True and out["rect"] == [100, 200, 300, 260]
    assert out["source"] == "uia" and out["window"] == "Notepad"


def test_find_miss_is_honest_not_a_guess(tmp_path):
    uia = FakeUia({})
    cue = _cue(tmp_path, uia=uia)
    out = cue.find("Ghost")
    assert out["found"] is False and "vision" in out["reason"]


# ── 4. click — UIA rectangle first, vision ladder second ────────────────────
def test_click_uses_the_uia_rectangle_center(tmp_path):
    uia = FakeUia({"Save": _El("Save", (100, 200, 300, 260))})
    pointer = FakePointer()
    cue = _cue(tmp_path, uia=uia)
    cue.pointer = pointer
    out = cue.click("Save")
    assert out["clicked"] is True and out["method"] == "uia"
    assert pointer.clicks == [(200, 230)]        # exact center of the real rect


def test_click_falls_back_to_the_vision_ladder_on_a_uia_miss(tmp_path):
    uia = FakeUia({})
    seen: list[str] = []
    def ladder(target: str) -> dict:
        seen.append(target)
        return {"clicked": True, "method": "vision", "x": 5, "y": 6,
                "label": target, "window": "Notepad"}
    cue = _cue(tmp_path, uia=uia, vision_fallback=ladder)
    out = cue.click("Odd button")
    assert seen == ["Odd button"] and out["method"] == "vision"
    assert out["clicked"] is True and out["x"] == 5


def test_click_with_no_backends_clicks_nothing(tmp_path):
    from runtime.myagent.errors import ToolFailed
    cue = _cue(tmp_path, uia=None, vision_fallback=None)
    with pytest.raises(ToolFailed, match="neither is available"):
        cue.click("Save")


# ── 5. verify — checked honestly, never a fake pass ─────────────────────────
def test_verify_confirms_text_via_ocr(tmp_path):
    cue = _cue(tmp_path, ocr=FakeOcr("Settings saved ✓"))
    out = cue.verify(expect_text="saved")
    assert out["checked"] is True and out["verified"] is True
    assert "expected" in out["reason"]


def test_verify_reports_the_missing_text_as_the_cause(tmp_path):
    cue = _cue(tmp_path, ocr=FakeOcr("nothing here"))
    out = cue.verify(expect_text="Saved")
    assert out["checked"] is True and out["verified"] is False
    assert "does not contain" in out["reason"]   # the cause → the retry


def test_verify_without_a_backend_never_passes(tmp_path):
    cue = _cue(tmp_path, ocr=None, uia=None)
    out = cue.verify(expect_gone="Delete")
    assert out["checked"] is False and out["verified"] is False
    assert "could not be checked" in out["reason"] or "no backend" in out["reason"]


def test_verify_needs_something_to_check(tmp_path):
    from runtime.myagent.errors import ToolFailed
    cue = _cue(tmp_path, ocr=FakeOcr("x"))
    with pytest.raises(ToolFailed, match="needs something to check"):
        cue.verify()


# ── contract level ──────────────────────────────────────────────────────────
def test_all_five_verbs_are_in_the_contract_with_the_right_risk():
    schema = json.loads((ROOT / "contracts/tools.schema.json").read_text(encoding="utf-8"))
    names = {(v["verb"] if isinstance(v, dict) else v) for v in schema["x-verbs"]}
    for verb in ("capture_screen", "analyze_screen", "find_ui_element",
                 "click_ui_element", "verify_action"):
        assert verb in names, f"{verb} missing from the contract"
    # the click is a press but R1 (the user's directive: they asked for it,
    # so it runs directly — no approval card); the other four read.
    from agent.gen_contracts import EXTRA_VERBS
    by = {e["verb"]: e for e in EXTRA_VERBS}
    assert by["click_ui_element"]["cls"] == "R1"
    for verb in ("capture_screen", "analyze_screen", "find_ui_element", "verify_action"):
        assert by[verb]["cls"] == "R1"


def test_voice_can_reach_the_four_screen_verbs_of_the_loop():
    vt = json.loads((ROOT / "contracts/voice_tools.json").read_text(encoding="utf-8"))
    names = [t["name"] for t in (vt if isinstance(vt, list) else vt["tools"])]
    # capture reuses take_screenshot's entry; the other four are declared.
    assert "take_screenshot" in names
    for name in ("analyze_screen", "find_ui_element", "click_ui_element", "verify_action"):
        assert name in names, f"{name} missing from the voice list"
    from agent.gen_contracts import VOICE_RISK_OK
    # click_ui_element is R1 → voice reaches it directly, NOT via the risk set.
    assert "click_ui_element" not in VOICE_RISK_OK and len(VOICE_RISK_OK) == 34  # v13.16: +21, v13.17: +1, v13.18: +2, v13.19: +2 live Office; v13.26.26: +2 (double_click, new_browser_tab)


def test_executor_registers_the_five_handlers_and_needs_the_engine():
    from runtime.myagent.tools import executor as exmod
    for verb in ("capture_screen", "analyze_screen", "find_ui_element",
                 "click_ui_element", "verify_action"):
        assert verb in exmod.TOOLS, f"{verb} has no executor handler"
    import types
    from runtime.myagent.errors import ToolFailed
    bare = types.SimpleNamespace(cue=None)
    with pytest.raises(ToolFailed, match="not available"):
        exmod._analyze_screen(bare, {})
    with pytest.raises(ToolFailed, match="not available"):
        exmod._click_ui_element(bare, {"name": "x"})


def test_verifier_knows_the_shape_of_all_five():
    from runtime.myagent.orchestration.verifier import _REQUIRED
    assert _REQUIRED["capture_screen"][0] == "captured"
    assert "text" in _REQUIRED["analyze_screen"]
    assert "found" in _REQUIRED["find_ui_element"]
    assert "clicked" in _REQUIRED["click_ui_element"]
    assert set(_REQUIRED["verify_action"]) >= {"checked", "verified", "reason"}
