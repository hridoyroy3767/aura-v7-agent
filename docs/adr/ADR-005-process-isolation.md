# ADR-005 — Process isolation: UI / Brain / Tools / Storage

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

One crash must not take the app down, and a limit that is not enforceable in the same process is not a limit.

## Decision

Four processes: Tauri host (UI + OS), Python runtime (brain, providers), tool executors, storage. They talk only over the authenticated IPC envelope.

## Consequences

- The agent runtime cannot open OS handles; it asks the host.
- A runtime crash is survivable: the host restarts it with backoff, then enters safe mode.
- Debugging spans processes, so the correlation id is mandatory on every log line.

## What is in the repository now

- code: `runtime/myagent/api/ipc.py, runtime/myagent/api/server.py`
- test: `tests/test_ipc.py::test_deadline_is_enforced, ::test_wrong_token_is_refused`

## What would force a revisit

No. Concessions here invalidate the sandbox claim in ADR-001.
