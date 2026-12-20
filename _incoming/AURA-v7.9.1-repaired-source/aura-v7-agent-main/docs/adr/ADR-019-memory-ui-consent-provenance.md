# ADR-019 — Memory UI requires explicit consent and records provenance

**Status:** accepted · implemented in `MemoryExplorer`, `MemoryManage` IPC, schema v3,
`Runtime.handle_memory_manage`, and the separately consented per-request picker in ADR-021

## Context

The encrypted memory CRUD manager existed but was not reachable from the desktop. Exposing a raw
write endpoint would not be enough: the user needs to see what is being stored, approve every
write/edit/delete, and distinguish records explicitly created by them from legacy rows whose
provenance is unknown. Memory retrieval must also remain separate from command planning until its
own consent model exists.

## Decision

- Add one generated `MemoryManage` IPC op with actions `list`, `search`, `remember`, `edit`, and
  `forget`; payload fields are bounded and unknown fields are rejected by the normal contract
  validator. The source model and `agent/gen_contracts.py` are updated; generated schemas are not
  hand-edited.
- Reads need no consent. Each write/edit/forget requires `consent: true` at both the UI and
  `MemoryManager` boundary; omitting or falsifying it returns `E_POLICY_DENY`.
- Schema v3 stores `provenance` and `consent_at`. Successful UI writes are recorded as
  `user_explicit`; older rows default to `legacy`. Text remains Vault-encrypted at rest.
- The Memory Explorer displays record text, kind, provenance and creation date. It has explicit
  edit/delete affordances, per-operation consent checkbox, an inline delete confirmation, input
  size limits and typed errors. The browser mock enforces the same explicit-consent rule for its
  in-memory demo records.
- Records are **not** automatically extracted, retrieved, or appended to planner prompts. The
  UI states this plainly. Selected context is an independent, per-request opt-in with provenance;
  its behavior and fail-closed side-effect restriction are specified in ADR-021.

## Consequences

- `tests/test_memory.py`, the runtime IPC tests and `MemoryExplorer.test.tsx` cover required
  consent, persisted provenance, encrypted storage, list/search/edit/forget, and preview behavior.
- The operation is authenticated by the existing per-session IPC token. It is not an approval
  card: consent is a direct, explicit UI action for personal local memory, independently rechecked
  in the runtime.
- Search decrypts at most 1000 active rows for literal substring matching; this is bounded but not
  a vector index. Memory editing UI is available, while cross-session retrieval into a plan is not.

## What would force a revisit

Any expansion of memory use beyond the per-request selection in ADR-021 must preserve explicit
user control, provenance labels, and tests proving that memory cannot authorize R2+ actions. If
the memory corpus grows beyond the current scan cap, add an encrypted search index or an opt-in
vector backend without storing plaintext search copies.
