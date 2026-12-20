# ADR-034: Early stop for screen recording — a host-written marker file

**Status:** Accepted (v7.8)
**Date:** 2026-12-19

## Context
`record_screen` runs inside the Python runtime's executor — while it records, that
runtime is busy. A "stop" button in the UI must work anyway, and nothing may fake a
stop it did not honour.

## Decision
1. The **desktop host (Tauri/Rust process)** owns the stop: `mark_recording_stop`
   creates `AURA_HOME/recording.stop`. It runs outside the runtime, so it works even
   while the runtime is blocked inside the recorder.
2. The **recorder polls the marker between frames** (both mp4 and GIF paths). On a
   stop it finishes the file and reports `stopped_early: true` with the ACTUAL
   elapsed seconds — never the requested duration.
3. The marker is cleared when a new take starts and after every take ends.
4. The button appears only in Tauri (`isTauri()`) — a dev browser cannot stop what
   it is not recording. A failed marker write returns false; the recorder's own
   2–120 s bound remains the guarantee.

## Consequences
- No new IPC op on the (serialized) runtime pipe; the stop path cannot deadlock
  behind the recording it is trying to stop.
- Voice has no stop verb (the voice tool path re-enters the busy runtime); the chat
  button is the control. A future executor-thread pool could add one.
