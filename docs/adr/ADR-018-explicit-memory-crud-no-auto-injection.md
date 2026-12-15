# ADR-018 — Memory is explicit, editable, and never silently injected

**Status:** accepted · implemented in `runtime/myagent/memory/manager.py` and `storage/db.py`

## Context

The SQLite schema already had memory rows and soft deletion, but no manager API. Automatic
extraction or retrieval into prompts would let the agent decide what to remember and let stale or
malicious text influence future actions without a user-visible choice.

## Decision

- `MemoryManager` exposes explicit `remember`, `edit`, `forget`, `list`, and `search` operations.
  There is no automatic memory creation and no automatic prompt injection in this slice.
- Memory text is trimmed, non-empty, limited to 2000 characters, and categorized as one of
  `fact`, `preference`, `project`, or `other`. Unknown kinds fail closed.
- Memory bodies are encrypted with the same local `Vault` used for turns. Search decrypts at most
  1000 active rows for a literal case-insensitive substring comparison (so `%` and `_` have no
  wildcard meaning); deleted records never appear in list/search. Forget is an idempotent soft delete.
- Vector indexing stays optional and is not required for the core memory contract.

## Consequences

- `tests/test_memory.py` covers CRUD, update, forget visibility, validation, uniqueness of IDs,
  and wildcard escaping. `audit.sh` probes explicit create/search/forget.
- The manager is exposed through `MemoryManage` and the Memory Explorer UI as specified in
  ADR-019. It still does not inject records into planner context.

## What would force a revisit

Before memory can inform plans, add explicit user controls for consent, provenance, expiry, and
which memories are eligible for retrieval. Retrieved memories must be labelled untrusted context
unless the user explicitly promotes them through a safe, auditable flow.
