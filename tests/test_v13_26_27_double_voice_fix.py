"""v13.26.27 — double-voice field fix (HP, 2026-12-29).

Report: while talking to the agent, a doubled voice comes from the other
side — "like two people talking". Three session logs (pid 7248 / 952 /
11696) show three sequential restarts with the complaint persisting
across all of them, which ruled out a one-off duplicate session and
pointed at the in-session audio path.

Code audit (use-live-voice.ts) found exactly one playback graph, one
socket at a time, guarded start/reconnect — but the MIC SEND was never
gated during playback: laptop-speaker energy leaking into the mic (AEC
does not always stop it) reached Gemini, which heard its own voice as
the user and talked over itself. The utterance endpointing already
acknowledged this leakage ("playback raises the start bar") but only
for local aggregates — the wire path stayed open.

Fixes pinned here:
1. Echo gate: while assistant audio plays, mic frames below
   BARGE_IN_LEVEL are measured but never sent (hard gate when barge-in
   is off); loud real speech still passes. Counted in diagnostics.
2. Single instance: a named Win32 mutex (raw FFI, no new crate so the
   --locked CI build is untouched) makes a second launch explain
   itself and exit instead of opening a second voice session.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS = ROOT / "apps/desktop/src/features/voice/use-live-voice.ts"
RS = ROOT / "apps/desktop/src-tauri/src/lib.rs"


def test_echo_gate_exists_and_is_wired():
    src = TS.read_text(encoding="utf-8")
    assert "export const BARGE_IN_LEVEL = 0.1;" in src
    # the gate sits in the mic callback, before folding/sending
    gate = src.index("playing.size > 0 && (options.allowInterruption === false || level < BARGE_IN_LEVEL)")
    send = src.index('send({ realtimeInput: { audio:', gate)  # after the gate: flushGate's send (v13.26.42) sits earlier in the file
    assert gate < send
    assert "echoGatedFrames += 1;" in src
    assert "echoGatedFrames," in src  # diagnostics surface


def test_gate_test_file_covers_the_field_case():
    test = (ROOT / "apps/desktop/src/features/voice/use-live-voice.measurement.test.tsx").read_text(
        encoding="utf-8")
    assert "v13.26.27 echo gate" in test
    assert "never sent, counted in diagnostics" in test
    assert "loud barge-in during playback still reaches the server" in test
    assert "without playback the mic flows exactly as before" in test


def test_single_instance_mutex_guard_in_rust_host():
    src = RS.read_text(encoding="utf-8")
    assert "CreateMutexW" in src
    assert "ERROR_ALREADY_EXISTS" in src
    assert "AURA-Desktop-SingleInstance-v1" in src
    assert "ensure_single_instance()" in src
    # guard runs before the builder (before sidecar/windows can start)
    assert src.index("if !ensure_single_instance()") < src.index("tauri::Builder::default()")


def test_no_new_cargo_dependency_for_the_guard():
    # raw FFI only — Cargo.lock must not gain a single-instance plugin
    cargo = (ROOT / "apps/desktop/src-tauri/Cargo.toml").read_text(encoding="utf-8")
    assert "single-instance" not in cargo
    assert "single_instance" not in cargo
