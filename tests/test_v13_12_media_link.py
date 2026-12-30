"""v13.12 round-2 fixes (the user's three asks, 2026-12-24):

1. MEDIA LINK — the panel's capture is real: the `ScreenPreview` IPC op runs
   the take_screenshot verb, base64-encodes the file and DELETES it before
   returning (STONIC's rule: a preview is never kept on disk).
2. `click_ui_element` runs without an approval card (R1 — the user asked for
   that click; pinned in test_v13_12_computer_use).
3. What AURA opens actually shows: `WindowsLauncher.activate_title` brings the
   target window to the front and never minimizes anything else; `start_uri`
   derives the window token from the URI it just opened.
"""
from __future__ import annotations

import base64
import pathlib
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code  # noqa: E402
from myagent.runtime import Runtime  # noqa: E402
from myagent.tools.apps import WindowsLauncher  # noqa: E402


# ── 1. ScreenPreview: capture → base64 → delete ─────────────────────────────
class _FakeExecutor:
    def __init__(self, screen: object, png: bytes = b"\x89PNG\r\n\x1a\npreview"):
        self.screen = screen
        self.png = png
        self.calls: list[str] = []

    def execute(self, verb: str, args: dict) -> SimpleNamespace:
        self.calls.append(verb)
        assert verb == "take_screenshot" and args == {}
        path = pathlib.Path(self._home) / "shot.png"
        path.write_bytes(self.png)
        return SimpleNamespace(data={"path": str(path), "width": 4, "height": 3})

    _home = "/tmp"


def test_screen_preview_encodes_and_deletes_the_file(tmp_path):
    ex = _FakeExecutor(screen=object())
    ex._home = str(tmp_path)
    stub = SimpleNamespace(executor=ex)
    out = Runtime.handle_screen_preview(stub)
    assert out["image_b64"] == base64.b64encode(ex.png).decode()
    assert out["width"] == 4 and out["height"] == 3
    assert ex.calls == ["take_screenshot"]
    # STONIC's rule: the preview file is gone before the reply leaves.
    assert not (tmp_path / "shot.png").exists()


def test_screen_preview_without_a_backend_is_an_honest_error():
    stub = SimpleNamespace(executor=SimpleNamespace(screen=None))
    with pytest.raises(AuraError) as ei:
        Runtime.handle_screen_preview(stub)
    assert ei.value.code is Code.E_RUNTIME_DOWN
    assert "not installed" in str(ei.value)


def test_screen_preview_is_in_the_ipc_contract():
    from myagent.api.ipc import OPS
    assert "ScreenPreview" in OPS and len(OPS) == 43   # v13.21 +Soul ops; v13.26 +12 Skill ops; MCP Phase 1 +5; v13.26.42 +3 Voice ops; v13.26.44 +2 task pause/resume
    schema = (pathlib.Path(__file__).resolve().parents[1] / "contracts/ipc.schema.json")
    import json
    spec = json.loads(schema.read_text(encoding="utf-8"))
    assert "ScreenPreview" in spec["properties"]["op"]["enum"]


# ── 3. window activation: the opened thing shows, nothing else is minimised ─
def test_uri_window_tokens():
    W = WindowsLauncher
    assert W._uri_window_token("https://www.youtube.com/watch?v=x") == "youtube"
    assert W._uri_window_token("https://github.com/hridoyroy3767") == "github"
    assert W._uri_window_token("ms-settings:privacy") == "Settings"
    assert W._uri_window_token("ms-settings:") == "Settings"
    # unknown schemes get NO token — activation never guesses.
    assert W._uri_window_token("steam://run/123") == ""
    assert W._uri_window_token("") == ""


def test_activate_title_is_a_safe_noop_off_windows():
    # This test machine is not Windows: honest '', no crash, no fake window.
    assert WindowsLauncher.activate_title("chrome", timeout=0.05) == ""
    assert WindowsLauncher.activate_title("", timeout=0.05) == ""


def test_start_uri_activates_the_window_it_opened(monkeypatch):
    import os
    import myagent.tools.apps as apps

    opened: dict[str, str] = {}
    monkeypatch.setattr(os, "startfile", lambda uri: opened.update(uri=str(uri)),
                        raising=False)
    def _no_chrome(spec):
        raise apps.ToolFailed("chrome not installed (test)")
    monkeypatch.setattr(apps, "installed_path", _no_chrome)
    calls: list[tuple] = []

    def fake_activate(self, pid, token, timeout: float = 1.5, **kw) -> dict:
        calls.append((pid, token))
        return {"success": True, "foreground": True, "window_found": True,
                "activated_title": "YouTube - Google Chrome"}

    monkeypatch.setattr(apps.WindowsLauncher, "activate_window", fake_activate)
    out = apps.WindowsLauncher().start_uri("https://www.youtube.com/watch?v=abc")
    assert opened["uri"].startswith("https://www.youtube.com/")
    assert calls == [(None, "youtube")]    # derived from the URI it just opened
    assert out["shell_accepted"] is True
    assert out["activated_window"] == "YouTube - Google Chrome"
    assert out["activation"]["foreground"] is True


def test_start_uri_activation_failure_still_opens(monkeypatch):
    import os
    import myagent.tools.apps as apps

    monkeypatch.setattr(os, "startfile", lambda uri: None, raising=False)
    monkeypatch.setattr(apps.WindowsLauncher, "activate_window",
                        lambda self, pid, token, timeout=1.5, **kw: {
                            "success": False, "foreground": False,
                            "activated_title": None, "error": "blocked"})
    out = apps.WindowsLauncher().start_uri("ms-settings:privacy")
    assert out["shell_accepted"] is True
    assert out["activated_window"] is None   # honest: nothing matched
    assert out["activation"]["foreground"] is False
