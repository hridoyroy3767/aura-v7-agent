# ADR-009 — Vector memory is optional, never mandatory

**Status:** accepted · **Lock:** soft · **Owner:** architect (P0)

## Context

A 350 MB memory ceiling and a +GB embedding model are incompatible; and a corrupt index must never be a broken app.

## Decision

Semantic recall is a best-effort layer over chat + FTS5. If the vector index is missing or corrupt, the app works with keyword search and offers a rebuild.

## Consequences

- Two quality tiers (keyword vs semantic), stated in the UI rather than hidden.
- Forgetting a memory soft-deletes the row and purges its vector in the same transaction.

## What is in the repository now

- code: `runtime/myagent/storage/db.py (FTS5)`
- test: `tests/test_storage.py::test_fts_finds_bangla_sql_and_english`

## What would force a revisit

If on-device embedding gets small enough to be free, it can become mandatory — measured, not assumed.
