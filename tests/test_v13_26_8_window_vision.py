"""v13.26.8 — field session 2026-12-27 21:22 (v13.26.7):

1. "agent display dekhte pacche na, minimize/maximize korte pacche na" —
   explain_screenshot hard-failed E_PROVIDER_UNAVAILABLE (Gemini 429 twice,
   OpenRouter 402 credits) leaving the agent blind although offline OCR is
   wired in; and minimize/maximize never ran because set_window_state
   demanded a window TITLE the user never spoke ("এটা মিনিমাইজ করো"), so
   the planner improvised pixel clicks instead of the deterministic verb.

Fixes pinned here: window verbs resolve an omitted/generic "this window"
to the real FOREGROUND window (HWND-verified); describe_image retries a
429 twice with backoff (the text path always did); explain_screenshot
falls back to a labelled local-OCR reading instead of dying blind.
"""
import json
import types
from pathlib import Path

import pytest

from myagent.errors import ProviderRateLimited, ProviderUnavailable, ToolFailed
from myagent.providers.router import Router
from myagent.tools.executor import (
    _close_window,
    _explain_screenshot,
    _set_window_state,
)

# ── fake WindowManager (patched at the class the executor imports) ─────────

class _FakeApi:
    def __init__(self):
        self.fg = 777
        self.state = "normal"
        self.shown: list[tuple[int, int]] = []
        self.closed_hwnd: int | None = None

    def get_foreground(self):
        return self.fg

    def window_state(self, hwnd):
        return self.state

    def show_window(self, hwnd, cmd):
        self.shown.append((hwnd, cmd))
        self.state = {6: "minimized", 3: "maximized", 9: "normal"}[cmd]

    def is_window(self, hwnd):
        return self.closed_hwnd is None

    def close_window(self, hwnd):
        self.closed_hwnd = hwnd
        return True


class _FakeMgr:
    instances: list = []

    def __init__(self):
        self.api = _FakeApi()
        _FakeMgr.instances.append(self)

    def _require(self):
        return self.api

    def find_window(self, pid=None, token=None, **kw):
        if token and "chrome" in token.casefold():
            return {"hwnd": 555, "title": "YouTube - Chrome"}
        return None

    def enumerate_windows(self):
        return [{"hwnd": 777, "title": "Notepad"},
                {"hwnd": 555, "title": "YouTube - Chrome"}]


@pytest.fixture
def fake_mgr(monkeypatch):
    _FakeMgr.instances.clear()
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _FakeMgr)
    return _FakeMgr


EX = types.SimpleNamespace()  # _set_window_state/_close_window don't use ex


def test_minimize_this_window_uses_foreground(fake_mgr):
    out = _set_window_state(EX, {"window": "this window", "state": "minimized"})
    api = _FakeMgr.instances[-1].api
    assert api.shown == [(777, 6)]           # SW_MINIMIZE on the foreground HWND
    assert out["window"] == "Notepad"        # the real title, from Windows
    assert out["state_after"] == "minimized" and out["applied"] is True


def test_maximize_with_omitted_window_uses_foreground(fake_mgr):
    out = _set_window_state(EX, {"state": "maximized"})
    api = _FakeMgr.instances[-1].api
    assert api.shown == [(777, 3)]           # SW_MAXIMIZE
    assert out["state_after"] == "maximized"


def test_bangla_this_window_token_uses_foreground(fake_mgr):
    out = _set_window_state(EX, {"window": "এটা", "state": "restored"})
    api = _FakeMgr.instances[-1].api
    assert api.shown == [(777, 9)]           # SW_RESTORE
    assert out["window"] == "Notepad"


def test_named_window_still_resolves_by_title(fake_mgr):
    out = _set_window_state(EX, {"window": "chrome", "state": "restored"})
    api = _FakeMgr.instances[-1].api
    assert api.shown == [(555, 9)]
    assert out["window"] == "YouTube - Chrome"


def test_unknown_window_fails_honestly(fake_mgr):
    with pytest.raises(ToolFailed, match="no open window matches"):
        _set_window_state(EX, {"window": "NoSuchAppXYZ", "state": "minimized"})


def test_close_this_window_uses_foreground(fake_mgr):
    out = _close_window(EX, {})
    api = _FakeMgr.instances[-1].api
    assert api.closed_hwnd == 777
    assert out["closed"] is True and out["window"] == "Notepad"


# ── describe_image: 429 is a burst, not a verdict ───────────────────────────

class _Vision:
    def __init__(self, fail_times):
        self.name = "fake-vision"
        self.calls = 0
        self.fail_times = fail_times

    def configured(self):
        return True

    def describe_image(self, png, prompt):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ProviderRateLimited("429 too many requests")
        return "a desktop with icons"


def test_describe_image_retries_429_then_succeeds(monkeypatch):
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda s: None)
    vision = _Vision(fail_times=2)
    router = Router(providers=[vision])
    assert router.describe_image(b"png", "describe") == "a desktop with icons"
    assert vision.calls == 3


def test_describe_image_gives_up_honestly_after_retries(monkeypatch):
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda s: None)
    vision = _Vision(fail_times=99)
    router = Router(providers=[vision])
    with pytest.raises(ProviderUnavailable, match="rate limited \\(429\\)"):
        router.describe_image(b"png", "describe")
    assert vision.calls == 3                 # 1 try + 2 retries, then named failure


# ── explain_screenshot: OCR eyes when cloud vision is quota-dead ───────────

class _DeadRouter:
    def describe_image(self, png, prompt):
        raise ProviderUnavailable(
            "no provider could describe the image — gemini: rate limited (429)")


class _StubOcr:
    def read(self, png):
        return "  Hello   screen\n\ntext here  "


def _shot_ex(tmp_path, monkeypatch, *, ocr):
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    ex = types.SimpleNamespace(router=_DeadRouter() if ocr is not None else None,
                               ocr=ocr, screen=None)
    return ex


def test_explain_falls_back_to_ocr_when_vision_dead(tmp_path, monkeypatch):
    ex = _shot_ex(tmp_path, monkeypatch, ocr=_StubOcr())
    out = _explain_screenshot(ex, {"path": str(tmp_path / "shot.png")})
    assert "Hello" in out["description"] and "screen" in out["description"]
    assert "OCR" in out["label"]
    assert out["path"].endswith("shot.png")


class _EmptyOcr:
    def read(self, png):
        return ""


def test_explain_fails_honestly_when_vision_and_ocr_both_dead(tmp_path, monkeypatch):
    ex = _shot_ex(tmp_path, monkeypatch, ocr=_EmptyOcr())
    ex.router = _DeadRouter()
    # hermetic on every OS: no foreground title to borrow (the Windows CI
    # runner HAS a desktop, so the real windows_foreground() would leak one)
    monkeypatch.setattr("myagent.perception.events.windows_foreground",
                        lambda: None)
    with pytest.raises(ToolFailed, match="could not describe the screen"):
        _explain_screenshot(ex, {"path": str(tmp_path / "shot.png")})


# ── contract: window is optional on the three verbs ────────────────────────

def _verb_schemas():
    path = Path(__file__).resolve().parent.parent / "contracts" / "tools.schema.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    found = {}

    def walk(node):
        if isinstance(node, dict):
            verb = node.get("verb")
            if verb in ("set_window_state", "close_window", "focus_window"):
                found[verb] = node.get("argsSchema") or {}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return found


def test_window_verbs_contract_window_is_optional():
    schemas = _verb_schemas()
    assert schemas["set_window_state"]["required"] == ["state"]
    assert schemas["close_window"]["required"] == []
    assert schemas["focus_window"]["required"] == []
