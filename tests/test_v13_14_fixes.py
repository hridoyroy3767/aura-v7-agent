"""v13.14 — field-fix regressions from runtime-5.log (2026-12-25).

1. HWND precedence bug: `_configure_user32` assigned the bare WINFUNCTYPE
   factory as EnumWindows' argtype on Windows (`getattr(...) or CFUNCTYPE(...)`
   short-circuit) → every EnumWindows call raised TypeError → open_app
   crashed and URI activation failed in ~30 ms (logged). The factory must be
   CALLED; pinned here with a WINFUNCTYPE-bearing fake ctypes module.
2. window_title_for must never crash a launch (polling helper degrades to "").
3. screen_click grab crash: 'ScreenCapture' object has no attribute 'grab' —
   wiring hands VisionControl the ScreenCapture; grab_rgb() is now its
   protocol-shaped public surface, and doctor's probe uses it too.
4. explain_screenshot needs no approval (user directive): "what is on the
   screen?" runs immediately — no Allow/Deny card. (v13.14.2 generalised
   this to every verb: the instruction is the consent.)
5. The managed/AURA-own browser is REMOVED (user directive): no `managed`
   arg, no tabview module, no Executor.tabview, no Playwright backend;
   links always open in the system default browser, read_page is HTTP.
"""
from __future__ import annotations

import ctypes
import dataclasses
import types
from ctypes import wintypes

import pytest

from myagent.errors import ToolFailed
from myagent.policy.policy import PolicyEngine
from myagent.tools.apps import AppLauncher, WindowsLauncher
from myagent.tools.executor import Executor
from myagent.tools.window_manager import _configure_user32, _shared_enum_cb_type


# ── 1. the WINFUNCTYPE precedence regression ────────────────────────────────
def test_enum_cb_type_shared_factory_called_once_and_configure_unpins():
    # v13.22.1 field fix (runtime-6.log 2026-12-25): EnumWindows.argtypes pin
    # on the process-global user32 function broke every other caller's
    # callback (pygetwindow focus/type/scroll crashed; AURA's own close too).
    calls = []

    def factory(*a):
        calls.append(a)
        return ctypes.CFUNCTYPE(*a)

    fake_ct = types.SimpleNamespace(
        WINFUNCTYPE=factory, CFUNCTYPE=ctypes.CFUNCTYPE,
        POINTER=ctypes.POINTER, c_int=ctypes.c_int)
    names = ("GetForegroundWindow", "EnumWindows", "GetWindowThreadProcessId",
             "GetWindowTextW", "GetClassNameW", "GetWindowTextLengthW",
             "IsWindow", "IsWindowVisible", "IsIconic", "ShowWindow",
             "SetForegroundWindow", "BringWindowToTop", "SwitchToThisWindow",
             "GetWindowRect", "IsZoomed", "PostMessageW")
    fake_u32 = types.SimpleNamespace(**{n: (lambda *a: None) for n in names})
    # the shared type: factory CALLED, exactly once, same object forever.
    first = _shared_enum_cb_type(fake_ct)
    second = _shared_enum_cb_type(fake_ct)
    assert first is second
    assert calls == [(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)]
    assert first is not factory
    assert list(first._argtypes_) == [wintypes.HWND, wintypes.LPARAM]
    # configure: restype pinned, argtypes deliberately left unset.
    _configure_user32(fake_u32, fake_ct)
    assert getattr(fake_u32.EnumWindows, "argtypes", None) is None
    assert fake_u32.EnumWindows.restype is wintypes.BOOL


# ── 2. window_title_for never crashes a launch ──────────────────────────────
def test_window_title_for_degrades_to_empty_when_user32_raises(monkeypatch):
    def boom(*a, **k):
        raise TypeError("item 1 in _argtypes_ has no from_param method")

    def ok(*a, **k):
        return 0

    fake_u32 = types.SimpleNamespace(
        GetForegroundWindow=ok, EnumWindows=boom, GetWindowThreadProcessId=ok,
        GetWindowTextW=ok, GetClassNameW=ok, GetWindowTextLengthW=ok,
        IsWindow=ok, IsWindowVisible=ok, IsIconic=ok, ShowWindow=ok,
        SetForegroundWindow=ok, BringWindowToTop=ok, SwitchToThisWindow=ok,
        GetWindowRect=ok)
    monkeypatch.setattr(ctypes, "windll",
                        types.SimpleNamespace(user32=fake_u32), raising=False)
    assert WindowsLauncher.window_title_for(1234) == ""


# ── 3. ScreenCapture.grab_rgb + VisionControl frames ────────────────────────
class _FakeFrames:
    def grab(self):
        return (b"\x01\x02\x03" * 4, 2, 2)


def test_screencapture_grab_rgb_and_visioncontrol_frames():
    from myagent.tools.screen import ScreenCapture
    from myagent.tools.vision_control import VisionControl

    cap = ScreenCapture(backend=_FakeFrames())
    rgb, w, h = cap.grab_rgb()
    assert (w, h) == (2, 2) and rgb.startswith(b"\x01\x02\x03")

    # exactly the wiring shape that crashed in the field:
    # VisionControl(frames=<ScreenCapture>)
    vc = VisionControl(frames=cap, vision=lambda png, prompt: "unused")
    rgb2, w2, h2 = vc._grab_frame()
    assert (rgb2, w2, h2) == (rgb, w, h)


# ── 4. explain_screenshot: no approval — runs on ask ────────────────────────
def test_explain_screenshot_needs_no_approval_in_the_contract():
    spec = PolicyEngine().registry.get("explain_screenshot")
    # v13.14.2: the class still describes the action (R2); the verdict is ALLOW
    # with no approval requirement — same shape as every other verb now.
    assert spec["riskClass"] == "R2"
    assert spec["verdict"] == "ALLOW"
    assert spec["requiresApproval"] is False


# v13.25.10 scope (supersedes the v13.25.3 five): + move/rename/copy/zip.
CONFIRM_NINE = ["copy_file", "empty_recycle_bin", "move_file", "rename_file",
                "send_message", "shutdown_pc", "submit_form", "trash", "zip_folder"]


def test_only_the_nine_approval_verbs_need_approval():
    # v13.25.3 (user directive, "smart" scope) superseded by v13.25.10 (spec
    # §4): nine verbs park for a human Allow/Deny — the original five
    # (trash R3, send_message + submit_form R4, empty_recycle_bin +
    # shutdown_pc high-impact R2) PLUS move_file / rename_file / copy_file /
    # zip_folder, which can destroy or relocate user data. write_file and
    # edit_spreadsheet confirm CONDITIONALLY in policy.decide (overwrite of
    # an unknown existing file) while staying contract-ALLOW. Everything
    # else stays instant ALLOW on the user's instruction; run_shell DENY.
    reg = PolicyEngine().registry
    assert sorted(v for v, s in reg.items() if s["requiresApproval"]) == CONFIRM_NINE
    assert sorted(v for v, s in reg.items() if s["verdict"] == "CONFIRM") == CONFIRM_NINE
    assert [v for v, s in reg.items() if s["verdict"] == "DENY"] == ["run_shell"]
    assert sum(1 for s in reg.values() if s["verdict"] == "ALLOW") == 77  # v13.26.26: +2 field verbs


def test_explain_screenshot_executes_without_any_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)

    class FakeScreen:
        def take_screenshot(self):
            return {"path": str(png), "width": 4, "height": 4, "bytes": len(png.read_bytes())}

    class FakeRouter:
        def describe_image(self, data, prompt):
            return "A Chrome window is open."

    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                  screen=FakeScreen(), router=FakeRouter())
    ev = ex.execute("explain_screenshot", {})          # no approval object at all
    assert ev.ok is True
    assert "Chrome window" in ev.data["description"]


# ── 5. the managed browser is gone ──────────────────────────────────────────
def test_open_url_schema_has_no_managed_arg():
    spec = PolicyEngine().registry.get("open_url")
    assert list(spec["argsSchema"]["properties"]) == ["url"]


def test_executor_has_no_tabview_and_tabview_module_is_gone():
    fields = {f.name for f in dataclasses.fields(Executor)}
    assert "tabview" not in fields
    with pytest.raises(ModuleNotFoundError):
        __import__("myagent.tools.tabview")


def test_browser_module_has_no_playwright_backend():
    import myagent.tools.browser as b
    assert not hasattr(b, "PlaywrightBackend")
    assert hasattr(b, "HttpFetchBackend")


def test_open_url_through_executor_always_system_browser(tmp_path):
    class FakeLauncher:
        def start_uri(self, url):
            return {"uri": url, "shell_accepted": True,
                    "activation": {"success": False, "foreground": False,
                                   "activated_title": None,
                                   "error": "blocked",
                                   "note": "the window was opened, but Windows "
                                           "did not allow bringing it to the foreground"}}

    ex = Executor(engine=PolicyEngine(allow_roots=(tmp_path.resolve(),)),
                  launcher=AppLauncher(backend=FakeLauncher()))
    ev = ex.execute("open_url", {"url": "https://www.youtube.com/watch?v=x"})
    assert ev.data["backend"] == "system"
    assert ev.data["managed"] is False
    assert ev.data["shell_accepted"] is True
    # FIX1 honesty rides along: launched, foreground NOT verified.
    assert ev.ok is True and ev.verified is False
    assert ev.data["launch_ok"] is True and ev.data["foreground_ok"] is False


def test_close_browser_tab_fails_loudly_without_chrome(monkeypatch):
    # v13.17 (supersedes the v13.14 refusal): the verb now drives the user's
    # OWN Chrome (select tab + Ctrl+W). With no Chrome window open it must
    # fail loudly — never silently pretend, never the old blanket refusal.
    from myagent.tools import window_manager as wm_mod
    from myagent.tools.executor import TOOLS
    class NoChrome:
        def enumerate_windows(self):
            return [{"title": "Notepad", "hwnd": 1}]
    monkeypatch.setattr(wm_mod, "WindowManager", NoChrome)
    with pytest.raises(ToolFailed, match="no Chrome window is open"):
        TOOLS["close_browser_tab"](Executor(), {"tab": "Gmail"})


# ── 6. Skills data parity: the page can never drift from the policy contract ──
def test_desktop_tool_registry_mirrors_the_policy_registry():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    desk = {t["verb"]: t for t in json.loads(
        (root / "apps/desktop/src/lib/tool-registry.json").read_text(encoding="utf-8"))}
    reg = PolicyEngine().registry
    assert set(desk) == set(reg)
    for verb, spec in reg.items():
        row = desk[verb]
        assert row["risk_class"] == spec["riskClass"], verb
        assert row["verdict"] == spec["verdict"], verb
        assert row["requires_approval"] == spec["requiresApproval"], verb
        assert row["category"] and row["category"] != "Other", verb   # grouped, never orphaned
        assert row["description"], verb          # the page never renders a blank row
    # the prose the page shows can never promise the removed approval token,
    # and no-argument verbs read as "none" (the page hides the Needs line)
    assert "approval_token" not in desk["send_message"]["args"]
    assert "approval_token" not in desk["submit_form"]["args"]
    assert desk["system_doctor"]["args"] == "none"
    assert "tab ref" not in desk["read_page"]["args"]


def test_desktop_voice_list_mirrors_the_contract_voice_list():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent

    def names(path):
        x = json.loads(Path(path).read_text(encoding="utf-8"))
        return [t["name"] for t in (x if isinstance(x, list) else x.get("tools", []))]

    assert names(root / "apps/desktop/src/lib/voice-tools.json") == \
        names(root / "contracts/voice_tools.json")
