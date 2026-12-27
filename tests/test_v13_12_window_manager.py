"""v13.12 P0 — the central WindowManager (the user's master-fix spec, 2026-12-24).

Mock-driven coverage of the spec's §11 scenarios: launch/activate/restore/
verify, blocked activation, missing handles, exited processes, multiple
windows per pid, and AURA never activating its own window. The Windows API
sits behind the injected fake — real-Windows runs live in
`test_window_activation_win11.py` (opt-in, skipped off Windows).
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

from myagent.errors import ToolFailed  # noqa: E402
from myagent.tools.window_manager import (  # noqa: E402
    SW_RESTORE, WindowManager,
)


class FakeApi:
    """A user32 stand-in with a real window table and a real foreground."""

    def __init__(self, windows, fg=0, allow_fg=True):
        self.windows = [dict(w) for w in windows]
        self.fg = fg
        self.allow_fg = allow_fg
        self.shown: list[tuple[int, int]] = []
        self.set_fg_calls: list[int] = []

    def enum_windows(self):
        return [dict(w) for w in self.windows]

    def get_foreground(self):
        return self.fg

    def is_window(self, h):
        return any(w["hwnd"] == h for w in self.windows)

    def show_window(self, h, cmd):
        self.shown.append((h, cmd))
        for w in self.windows:
            if w["hwnd"] == h:
                w["iconic"] = False

    def set_foreground(self, h):
        self.set_fg_calls.append(h)
        if self.allow_fg and self.is_window(h):
            self.fg = h
            return True
        return False

    def get_window_rect(self, h):
        for w in self.windows:
            if w["hwnd"] == h:
                return tuple(w.get("rect") or (0, 0, 1024, 768))
        return None

    def bring_to_top(self, h):
        return self.is_window(h)

    def switch_to(self, h):
        if self.allow_fg and self.is_window(h):
            self.fg = h


def _win(hwnd, pid, title, visible=True, iconic=False):
    return {"hwnd": hwnd, "pid": pid, "title": title,
            "visible": visible, "iconic": iconic}


# ── 1/2/4/13: launch → identify → activate → VERIFY the foreground HWND ────
def test_activate_new_application_window_and_verify_foreground():
    api = FakeApi([_win(10, 77, "Notepad"), _win(99, 1, "Other")], fg=99)
    r = WindowManager(api=api).activate(pid=77, retries=0, timeout=0.05)
    assert r["success"] is True
    assert r["process_started"] is None          # only claimed when a caller passed it
    assert r["window_found"] and r["window_visible"]
    assert r["foreground"] is True and r["focused"] is True
    assert r["target_pid"] == 77 and r["target_hwnd"] == 10
    assert api.get_foreground() == 10            # STEP 6: verified, not assumed
    assert r["error"] is None and r["note"] == "brought to the foreground"


def test_activate_existing_window_by_title_token():
    api = FakeApi([_win(20, 5, "YouTube - Google Chrome"),
                   _win(21, 5, "Other tab")], fg=0)
    r = WindowManager(api=api).activate(token="youtube", retries=0, timeout=0.05)
    assert r["success"] and r["target_hwnd"] == 20   # first matching visible window
    assert r["activated_title"].startswith("YouTube")


def test_activate_background_window_bring_it_forward():
    api = FakeApi([_win(30, 6, "Settings"), _win(31, 9, "AURA chat")], fg=31)
    r = WindowManager(api=api).activate(token="settings", retries=0, timeout=0.05)
    assert r["success"] and api.get_foreground() == 30


# ── 3: a minimized target is RESTORED (only it) ────────────────────────────
def test_restore_minimized_window_before_activation():
    api = FakeApi([_win(40, 7, "Calculator", iconic=True)])
    r = WindowManager(api=api).activate(token="calc", retries=0, timeout=0.05)
    assert r["success"] and r["window_restored"] is True
    assert api.shown == [(40, SW_RESTORE)]        # SW_RESTORE=9, only the target


# ── 5/6/7: the URI tokens the launch paths use ─────────────────────────────
def test_uri_tokens_for_browser_settings_and_display():
    from myagent.tools.apps import WindowsLauncher as W
    assert W._uri_window_token("https://www.youtube.com/watch?v=x") == "youtube"
    assert W._uri_window_token("ms-settings:privacy") == "Settings"
    assert W._uri_window_token("ms-settings:display") == "Settings"  # Display Settings
    assert W._uri_window_token("ms-settings:about") == "Settings"
    assert W._uri_window_token("steam://run/1") == ""                # no guess, no activate


# ── 8/9: File Explorer at a location (spec §5F) ────────────────────────────
def test_resolve_folder_known_names_and_honest_missing(tmp_path, monkeypatch):
    from myagent.tools import apps as apps_mod
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    assert apps_mod.resolve_folder("downloads").endswith("Downloads")
    assert apps_mod.resolve_folder("home") == str(tmp_path)
    with pytest.raises(ToolFailed, match="no such folder"):
        apps_mod.resolve_folder("definitely-not-a-folder")
    with pytest.raises(ToolFailed, match="empty"):
        apps_mod.resolve_folder("   ")


def test_executor_open_folder_uses_the_launcher_and_carries_activation():
    from myagent.tools.executor import _open_folder

    class FakeLauncher:
        def open_folder(self, path):
            return {"opened": True, "path": path, "pid": 42,
                    "window_title": "Downloads",
                    "activated_window": "Downloads",
                    "activation": {"success": True, "foreground": True}}

    import tempfile, os
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, "Downloads"))
    ex = SimpleNamespace(launcher=FakeLauncher())
    old = os.environ.get("USERPROFILE")
    os.environ["USERPROFILE"] = home
    try:
        out = _open_folder(ex, {"path": "downloads"})
    finally:
        if old is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = old
    assert out["folder"] == "downloads"
    assert out["opened"] is True and out["path"].endswith("Downloads")
    assert out["activation"]["foreground"] is True


def test_open_folder_is_registered_and_reachable():
    from myagent.tools.executor import TOOLS
    from agent.gen_contracts import EXTRA_VERBS, VOICE_TOOLS
    assert "open_folder" in TOOLS
    by = {e["verb"]: e for e in EXTRA_VERBS}
    assert by["open_folder"]["cls"] == "R1"       # ALLOW — no card, typed or voice
    voice = {t["name"] for t in VOICE_TOOLS}
    assert "open_folder" in voice


# ── 10/11: missing window / exited process → honest failure, never success ─
def test_missing_window_is_an_honest_failure():
    r = WindowManager(api=FakeApi([])).activate(token="ghost", retries=0, timeout=0.05)
    assert r["success"] is False and r["window_found"] is False
    assert r["foreground"] is False and r["error"] == "target window not found"
    assert "no matching window" in (r["note"] or "")


def test_exited_process_leaves_no_window_to_activate():
    # pid 555 is gone: no window carries it, the token finds nothing either.
    r = WindowManager(api=FakeApi([_win(1, 1, "Other")])).activate(
        pid=555, token="gone-app", retries=0, timeout=0.05)
    assert r["success"] is False and r["target_hwnd"] is None
    assert r["error"] == "target window not found"


# ── 12: Windows blocks activation → the verdict says so, bounded retries ───
def test_activation_denial_is_honest_and_bounded():
    api = FakeApi([_win(30, 6, "Chrome")], fg=0, allow_fg=False)
    r = WindowManager(api=api).activate(token="chrome", retries=2, timeout=0.05)
    assert r["success"] is False and r["foreground"] is False
    assert "blocked" in r["error"]
    assert r["attempts"] == 3                      # retries=2 → at most 3 tries
    assert len(api.set_fg_calls) <= 3 * 2          # bounded focus attempts, no stealing loop
    assert any(s["stage"] == "foreground_verification" and not s["ok"] for s in r["stages"])
    assert "ask the user to switch to it" in (r["note"] or "")


# ── 14: multiple windows, one pid — pid wins over a misleading token ───────
def test_pid_identification_beats_a_similar_title():
    api = FakeApi([_win(50, 77, "Report - Word"),
                   _win(51, 88, "Word")])
    w = WindowManager(api=api).find_window(pid=77, token="word")
    assert w["hwnd"] == 50                         # OUR process's window, not any 'Word'


def test_multiple_visible_windows_same_pid_first_titled_wins():
    api = FakeApi([_win(60, 7, ""), _win(61, 7, "First"), _win(62, 7, "Second")])
    w = WindowManager(api=api).find_window(pid=7)
    assert w["hwnd"] == 61                         # untitled ghosts are never targets


# ── 15: AURA never activates its own window ────────────────────────────────
def test_aura_own_window_is_never_a_target():
    api = FakeApi([_win(70, 1234, "AURA"), _win(71, 55, "Settings")])
    wm = WindowManager(api=api, own_pid=1234)
    assert wm.find_window(pid=1234) is None        # own pid excluded
    assert wm.find_window(token="aura") is None    # own title excluded
    r = wm.activate(token="aura", retries=0, timeout=0.05)
    assert r["success"] is False                   # nothing else matched either
    # a DIFFERENT window whose title merely contains the token is fair game
    w = WindowManager(api=api, own_pid=1234).find_window(token="settings")
    assert w["hwnd"] == 71


# ── launch paths carry the structured verdict (spec §7 evidence) ───────────
def test_launch_evidence_carries_the_activation_verdict(monkeypatch):
    import subprocess
    from myagent.tools import apps as apps_mod

    monkeypatch.setattr(apps_mod, "installed_path",
                        lambda spec: r"C:\fake\app.exe")

    class FakeProc:
        pid = 4242

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr(apps_mod.WindowsLauncher, "_wait_window",
                        staticmethod(lambda pid, timeout: "Fake App"))
    monkeypatch.setattr(apps_mod.WindowsLauncher, "activate_window",
                        lambda self, pid, token, timeout=1.5, **kw: {
                            "success": True, "foreground": True,
                            "activated_title": "Fake App", "error": None})
    out = apps_mod.WindowsLauncher().launch("notepad", {"path": r"C:\fake\app.exe"})
    assert out["launched"] is True and out["pid"] == 4242
    assert out["activated_window"] == "Fake App"
    assert out["activation"]["foreground"] is True
    # start_uri verdict shape (the youtube/settings path)
    assert "activation" in out


# ── diagnostics (spec §12) ─────────────────────────────────────────────────
def test_diagnostics_report_names_the_failing_stage():
    api = FakeApi([_win(80, 9, "Display")], fg=0, allow_fg=False)
    r = WindowManager(api=api).activate(token="display", retries=0, timeout=0.05)
    rep = r["report"]
    for line in ("WINDOW ACTIVATION DIAGNOSTICS", "Windows API: Available",
                 "Target Process: Found", "Target Window: Found",
                 "Window Visible: Yes", "Foreground Activation: Blocked",
                 "Foreground Verification: Failed", "Final Status: FAILED"):
        assert line in rep, f"missing diagnostics line: {line}"


def test_diagnose_pre_flight_without_acting():
    api = FakeApi([_win(81, 9, "Notepad")], fg=81)
    r = WindowManager(api=api).diagnose(token="notepad")
    assert r["success"] is True and r["foreground"] is True
    assert r["report"].endswith("Final Status: SUCCESS")
    assert api.set_fg_calls == []                   # diagnose never acts


@pytest.mark.skipif(os.name == "nt", reason="off-Windows behaviour only — on Windows the real Win32Api answers")
def test_off_windows_activation_is_an_honest_unavailable_result():
    # no injected api, no user32 here: named failure, never a fake foreground
    r = WindowManager(api=None).activate(token="chrome", timeout=0.05)
    assert r["success"] is False and r["foreground"] is False
    assert r["windows_api"] == "unavailable"
    assert r["error"]


# ── §9: every provider surface sees the same launching tools ───────────────
def test_launch_verbs_reachable_by_chat_registry_and_voice():
    schema = json.loads((ROOT / "contracts/tools.schema.json").read_text(encoding="utf-8"))
    by = schema["x-verbs"]
    for verb in ("open_app", "open_url", "open_windows_settings",
                 "play_youtube", "open_folder"):
        assert verb in by, f"{verb} missing from the shared registry"
        assert by[verb]["riskClass"] in ("R0", "R1"), f"{verb} must run without a card"
        assert by[verb]["verdict"] == "ALLOW"
    # voice (the Live session's declarations) reaches the same launch set
    vt = json.loads((ROOT / "contracts/voice_tools.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in (vt if isinstance(vt, list) else vt["tools"])}
    for name in ("open_app", "open_url", "open_windows_settings",
                 "play_youtube", "open_folder"):
        assert name in names, f"{name} missing from the voice allow-list"
    # and the executor really implements them (the model never hits a stub)
    from myagent.tools.executor import TOOLS
    for verb in ("open_app", "open_url", "open_windows_settings",
                 "play_youtube", "open_folder"):
        assert verb in TOOLS, f"{verb} has no executor handler"


# ── §26: the CUE never targets AURA's own application UI ───────────────────
def test_own_window_rect_from_the_api():
    api = FakeApi([_win(90, 1234, "AURA"), _win(91, 5, "App")])
    api.windows[0]["rect"] = (10, 10, 410, 310)
    wm = WindowManager(api=api, own_pid=1234)
    assert wm.own_window_rect() == (10, 10, 410, 310)
    # nothing own → None (no invented rect)
    assert WindowManager(api=FakeApi([_win(92, 5, "App")]),
                         own_pid=1234).own_window_rect() is None


def test_cue_analyze_drops_aura_own_elements():
    from myagent.tools.computer_use import ComputerUse

    class Uia:
        def snapshot(self, title):
            return [{"name": "Save", "rect": [500, 400, 600, 430]},
                    {"name": "AURA Send", "rect": [10, 10, 90, 30]}]

    cue = ComputerUse(uia=Uia(), own_rect=lambda: (0, 0, 400, 300))
    out = cue.analyze(window="Some App")
    names = [e["name"] for e in out["elements"]]
    assert names == ["Save"]                    # AURA's own button filtered out
    assert out["elements_count"] == 1


def test_cue_find_refuses_a_match_inside_auras_own_window():
    from types import SimpleNamespace
    from myagent.tools.computer_use import ComputerUse

    class Uia:
        def find(self, title, name, control_type):
            return SimpleNamespace(rect=(10, 10, 110, 40),
                                   name="Allow", control_type="Button")

    cue = ComputerUse(uia=Uia(), own_rect=lambda: (0, 0, 400, 300))
    out = cue.find("Allow", window="AURA")
    assert out["found"] is False
    assert "AURA's own window" in out["reason"]
    assert "screen_click" in out["reason"]       # the intentional escape hatch


def test_cue_click_vision_rung_refuses_aura_own_coordinates():
    from myagent.tools.computer_use import ComputerUse

    class Uia:  # rung 1 misses → the vision ladder runs
        def find(self, *a):
            return None

    cue = ComputerUse(uia=Uia(),
                      vision_fallback=lambda name: {"clicked": True,
                                                    "x": 100, "y": 100},
                      own_rect=lambda: (0, 0, 400, 300))
    with pytest.raises(ToolFailed, match="AURA's own window"):
        cue.click("Send", window="AURA")

    # a hit OUTSIDE AURA's window clicks normally
    cue2 = ComputerUse(uia=Uia(),
                       vision_fallback=lambda name: {"clicked": True,
                                                     "x": 900, "y": 500},
                       own_rect=lambda: (0, 0, 400, 300))
    out = cue2.click("Send", window="Some App")
    assert out["clicked"] is True and out["x"] == 900


def test_cue_without_own_rect_never_filters():
    # no own_rect injected (non-Windows / degraded) → nothing is excluded
    from myagent.tools.computer_use import ComputerUse

    class Uia:
        def snapshot(self, title):
            return [{"name": "Anything", "rect": [10, 10, 90, 30]}]

    cue = ComputerUse(uia=Uia())
    out = cue.analyze(window="W")
    assert out["elements_count"] == 1
