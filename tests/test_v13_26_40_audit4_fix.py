"""v13.26.40 audit-4 pins (WIN-01 logging, VOICE-01 supervisor, UI-01 mute).

Sandbox honesty: the voice-supervisor and mute-button pins are SOURCE pins
(the socket choreography is covered by the vitest unit pins); the WIN-01
logging test runs the REAL WindowManager.activate() against a fake Win32
backend and asserts the INFO trail lands in the session log — real
foreground proof on the HP desktop stays with the opt-in Win11 rig
(`AURA_WIN_IT=1`, tests/test_window_activation_win11.py).
"""
from __future__ import annotations

import logging
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------------- VOICE-01: unlimited supervised reconnect ----------------

def test_voice_supervisor_never_exhausts_on_network_failures():
    src = _read("apps/desktop/src/features/voice/use-live-voice.ts")
    # The old terminal path (5 attempts -> fail "reconnect-exhausted" ->
    # release() kills mic/socket/AudioContext) must be GONE.
    assert "reconnect-exhausted" not in src
    assert "MAX_RECONNECT_ATTEMPTS" not in src
    # Backoff plateaus at 30s instead of ending.
    assert "30000" in src
    # The reconnecting event carries attempt + delay for honest UI captions.
    assert "attempt: reconnectAttempts + 1, delayMs: delay" in src


def test_voice_supervisor_classifies_permanent_refusals():
    src = _read("apps/desktop/src/features/voice/use-live-voice.ts")
    assert "PERMANENT_CLOSE_CODES" in src
    assert "isPermanentVoiceError" in src
    assert "AUTH_ERROR_MESSAGE" in src
    # Permanent classification is actually consulted on the close/mint paths.
    assert "PERMANENT_CLOSE_CODES.has(event.code)" in src
    assert "isPermanentVoiceError(error)" in src


def test_voice_stop_cancels_every_retry():
    src = _read("apps/desktop/src/features/voice/use-live-voice.ts")
    stop_body = src[src.index("function stop()"):]
    assert "userStopped = true" in stop_body[:400]
    assert "clearTimeout(reconnectTimer)" in stop_body[:400]


def test_voice_engine_long_outage_caption_is_honest():
    src = _read("apps/desktop/src/bridge/VoiceEngine.tsx")
    assert "Network unavailable — still trying to reconnect" in src
    assert "attempt ${attempt}" in src


# ---------------- UI-01: visible production Mute button ----------------

def test_corecard_has_visible_mute_unmute_button():
    src = _read("apps/desktop/src/gen1/components/dashboard.tsx")
    assert "MUTE MIC" in src
    assert "UNMUTE MIC" in src
    # v13.26.41: the button posts the GEN-1 route (shim translates it to
    # the bridge /voice/mute); the direct bridge path 404'd in the shim.
    assert 'post("/v1/agent/mute"' in src
    assert 'aria-label={muted ? "Unmute microphone" : "Mute microphone"}' in src
    css = _read("apps/desktop/src/gen1/styles.css")
    assert ".mutebtn" in css


# ---------------- WIN-01: foreground attempts reach the session log ----------------

class _LoggingFakeApi:
    """Win32Api-shaped fake whose set_foreground really takes effect."""

    def __init__(self, windows):
        self._windows = windows
        self._fg = 0

    def enum_windows(self):
        return [dict(w) for w in self._windows]

    def get_foreground(self):
        return self._fg

    def is_window(self, hwnd):
        return any(w["hwnd"] == hwnd for w in self._windows)

    def show_window(self, hwnd, cmd):
        pass

    def set_foreground(self, hwnd):
        self._fg = hwnd
        return True

    def bring_to_top(self, hwnd):
        return True

    def switch_to(self, hwnd):
        pass

    def get_window_rect(self, hwnd):
        return (0, 0, 800, 600)


def test_window_activation_logs_hwnd_and_foreground_verdict(caplog):
    from myagent.tools.window_manager import WindowManager

    win = {"hwnd": 4242, "pid": 31337, "title": "Watch - Video Site - Google Chrome",
           "class": "Chrome_WidgetWin_1", "visible": True, "iconic": False}
    wm = WindowManager(api=_LoggingFakeApi([win]))
    with caplog.at_level(logging.INFO, logger="myagent.tools.window_manager"):
        result = wm.activate(pid=31337, retries=0)
    assert result["success"] is True
    assert result["foreground"] is True
    text = caplog.text
    # Chosen target, verified foreground HWND, and the final verdict all
    # reach the log the user can send on failure (the v13.26.39 gap).
    assert "window activate: attempt=1 target hwnd=4242" in text
    assert "foreground=True target_hwnd=4242 foreground_hwnd=4242" in text
    assert "window activate done: success=True foreground=True" in text


def test_window_manager_source_has_stage_logging():
    src = _read("runtime/myagent/tools/window_manager.py")
    assert 'log.info("window activate done:' in src
    assert 'log.info("window activate: foreground=%s' in src
    assert 'log.info("window activate: attempt=%s target hwnd=%s' in src
    assert "no matching window (attempt=%s" in src


# ---------------- AUTH-01/02: design recorded, nothing overclaimed ----------------

def test_audio_authentication_plan_is_design_only_and_honest():
    plan = _read("AUDIO_AUTHENTICATION_PLAN.md")
    assert "fail-closed" in plan
    assert "Enrollment" in plan
    # v13.26.42: implemented (enrollment-gated) — the plan says so plainly
    # and keeps the honest calibration/liveness limits visible.
    assert "IMPLEMENTED in v13.26.42" in plan
    assert "calibrate" in plan
