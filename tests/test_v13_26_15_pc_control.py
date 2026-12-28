"""v13.26.15 — Settings → PC control is real, not a demo.

Audit verdict (option by option, UI → shim → runtime → executor → capture):
  - Enable PC control / Screen observation / Monitor index: saved to the
    frontend store and read by NOBODY. The executor now loads pc prefs per
    call and refuses click/type/launch verbs when disabled and screen-read
    verbs when observation is off; the monitor index reaches the capture
    backend (UI 0 = primary).
  - Emergency stop shortcut: never registered (Electron-era hint, no Rust
    command) — wired in the Rust host + shim (see the frontend tests).
  - Overlays / outline / activity pill / click marker: no renderer existed —
    now a real transparent overlay window driven by pc.action events.

These tests pin the Python half: prefs sanitize/round-trip, both gates,
monitor mapping, and that unrelated verbs are untouched.
"""
from __future__ import annotations

import pytest

from myagent.errors import AuraError, ToolFailed
from myagent.policy.policy import PolicyEngine
from myagent.storage.db import Store
from myagent.tools.executor import Executor
from myagent.tools.pc_prefs import (DEFAULT_PC_PREFS, load_pc_prefs,
                                    save_pc_prefs)
from myagent.tools.screen import pick_monitor


@pytest.fixture()
def store(tmp_path):
    return Store(tmp_path / "pc.db")


def _executor(store, **kw):
    return Executor(engine=PolicyEngine(), store=store, **kw)


# ── prefs ───────────────────────────────────────────────────────────────────
def test_defaults_when_unset(store):
    assert load_pc_prefs(store) == DEFAULT_PC_PREFS
    assert load_pc_prefs(None) == DEFAULT_PC_PREFS


def test_round_trip_and_sanitize(store):
    saved = save_pc_prefs(store, {"enabled": False, "screen_observation": False,
                                  "monitor_index": 2})
    assert saved == {"enabled": False, "screen_observation": False, "monitor_index": 2}
    assert load_pc_prefs(store) == saved
    # garbage in → clamped/ignored, never a crash, never a flipped switch
    saved = save_pc_prefs(store, {"enabled": "yes", "monitor_index": 99})
    assert saved["enabled"] is True           # non-bool ignored → default ON
    assert saved["monitor_index"] == 7        # clamped to the sane range
    saved = save_pc_prefs(store, {"monitor_index": -3})
    assert saved["monitor_index"] == 0
    saved = save_pc_prefs(store, {"monitor_index": True})
    assert saved["monitor_index"] == 0        # bool is not a monitor number
    saved = save_pc_prefs(store, "not a dict")
    assert saved == DEFAULT_PC_PREFS


# ── executor gates ──────────────────────────────────────────────────────────
def test_pc_control_off_refuses_click_type_launch(store):
    save_pc_prefs(store, {"enabled": False})
    ex = _executor(store)
    for verb, args in [("open_app", {"app": "notepad"}),
                       ("screen_click", {"target": "the red button"}),
                       ("screen_type", {"text": "hello"}),
                       ("click_ui_element", {"target": "OK"}),
                       ("open_folder", {"path": "."})]:
        with pytest.raises(AuraError) as ei:
            ex.execute(verb, args)
        assert ei.value.code.value == "E_POLICY_DENY"
        assert "PC control is turned off" in str(ei.value)


def test_observation_off_refuses_screen_reads_but_not_clicks(store):
    save_pc_prefs(store, {"screen_observation": False})
    ex = _executor(store)
    for verb, args in [("take_screenshot", {}),
                       ("analyze_screen", {}),
                       ("explain_screenshot", {"question": "what is shown?"})]:
        with pytest.raises(AuraError) as ei:
            ex.execute(verb, args)
        assert "Screen observation is turned off" in str(ei.value)
    # screen_click is a CONTROL verb, not an observation verb: with control
    # ON it passes the gate and fails later on the missing Windows backend —
    # a ToolFailed, never the observation refusal.
    with pytest.raises(ToolFailed):
        ex.execute("screen_click", {"target": "the red button"})


def test_unrelated_verbs_unaffected_when_both_off(store):
    save_pc_prefs(store, {"enabled": False, "screen_observation": False})
    ex = _executor(store)
    ev = ex.execute("calculate", {"expression": "6*7"})
    assert ev.data.get("result") == 42 or ev.data.get("value") == 42 or ev.ok


def test_gate_message_names_the_setting(store):
    save_pc_prefs(store, {"enabled": False})
    with pytest.raises(AuraError) as ei:
        _executor(store).execute("open_app", {"app": "notepad"})
    assert "Settings → PC control" in str(ei.value)


def test_monitor_index_reaches_capture_backend(store):
    save_pc_prefs(store, {"monitor_index": 1})

    class FakeBackend:
        monitor_index = None
        def grab(self): return b"", 1, 1

    class FakeScreen:
        backend = FakeBackend()

    ex = _executor(store)
    ex.screen = FakeScreen()
    ex.execute("calculate", {"expression": "1+1"})  # any verb syncs the backend
    assert FakeScreen.backend.monitor_index == 1


# ── monitor mapping (mss: [0]=union, [1]=primary, [2..]=rest) ──────────────
def test_pick_monitor_mapping():
    mons = ["union", "primary", "second", "third"]
    assert pick_monitor(mons, None) == "union"     # legacy default untouched
    assert pick_monitor(mons, 0) == "primary"      # UI: 0 = primary monitor
    assert pick_monitor(mons, 1) == "second"
    assert pick_monitor(mons, 2) == "third"
    assert pick_monitor(mons, 9) == "primary"      # out of range → primary
    assert pick_monitor(["union"], 0) == "union"   # single-screen desk
    assert pick_monitor([], 0) is None
