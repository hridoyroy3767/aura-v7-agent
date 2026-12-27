# ADR-008 — JSONL trace + replay for every request

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

Without replay you cannot answer "why did it send that?" — and that question always comes after the damage.

## Decision

Every request writes ordered traces (SQLite + JSONL) with redacted payloads, enough to replay the decision path and reproduce the same verdict.

## Consequences

- Trace data is written through a redactor: secrets never enter the trace.
- Trace size is bounded; retention is a setting.

## What is in the repository now

- code: `runtime/myagent/storage/db.py`
- test: `tests/test_storage.py::test_traces_redact_secrets_and_replay_in_order`

## What would force a revisit

No.
