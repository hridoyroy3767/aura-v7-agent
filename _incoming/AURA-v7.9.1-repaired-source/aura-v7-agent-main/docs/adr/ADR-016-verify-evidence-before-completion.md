# ADR-016 — Verify evidence before marking a task complete

**Status:** accepted · implemented in `runtime/myagent/orchestration/verifier.py` and wired into
`Runtime` before `COMPLETED`

## Context

The runtime previously treated every successful return from `Executor.execute()` as verified and
completed the task. That made the `Evidence.verified` boolean a self-assertion: a malformed or
fabricated-looking payload could pass through as success. Also, `open_app` only resolved an
allow-listed executable; the actual launch belongs to the desktop host, so the runtime could not
honestly claim that the app had opened.

## Decision

- Add a small, side-effect-free verifier with three outcomes: `ok`, `uncertain`, and `failed`.
- For success, require the executor success bit, the verified bit, a known verb, non-negative
  timing, and the verb's required evidence fields. Hashes, snapshots, byte counts, trust labels,
  read-back values and container types are checked where relevant.
- A failed executor result stays failed. Missing, malformed, unknown or unsupported evidence is
  uncertain — never upgraded to `ok` from a generic `success` field.
- `open_app` remains uncertain until a host-observed launch result exists. The tool currently
  resolves the executable only; it does not launch a process.
- Runtime attaches the verification result to each evidence item. An uncertain item ends the task
  as `FAILED` with `E_VERIFY_FAILED`; the runtime does not proceed to later steps or mark the task
  completed. The trace records only the verb and generic reason, not evidence contents.

## Consequences

- `tests/test_verifier.py` covers a fabricated/bare success, page trust/hash evidence, executor
  failure, host-side app resolution, and file-write hash shape. A runtime integration test proves
  malformed success evidence cannot complete a task.
- Existing executor evidence remains visible to the UI; each result also carries a compact
  `verification` object. Existing successful read/write/browser flows retain their completion
  behavior when their evidence is complete.
- This verifier checks evidence shape and explicit trust markers, not the external world's truth
  in every case. A later host-result event or independent re-read can strengthen side-effect
  verification without moving policy decisions out of the gate.

## What would force a revisit

If results can cross an untrusted process boundary before verification, typed shape alone is not
provenance; add a runtime-owned attestation or authenticated IPC binding. If a real `open_app`
backend is introduced, it must return a host-observed PID/window identity before the verifier
returns `ok`.
