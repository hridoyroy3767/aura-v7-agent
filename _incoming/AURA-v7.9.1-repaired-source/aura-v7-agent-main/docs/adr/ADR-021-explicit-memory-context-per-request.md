# ADR-021: Memory enters planning only by explicit per-request selection

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

ADR-019 kept saved memory out of planner prompts until a separate opt-in/provenance model existed.
The user needs an explicit UI control and must be able to see exactly which saved records would be
sent for one request. Saved text may be stale, mistaken, or contain instructions copied from an
untrusted source; it must never become authority or silently authorize an action.

## Decision

- Add a Command Center checkbox that explicitly consents to memory use for the current request.
  When enabled, fetch the bounded memory list and require the user to select 1–3 exact records.
  Display each selected record's text, kind, and provenance before submission.
- Send only the selected opaque record IDs plus `use_memory_context: true`. The saved preference
  is never persisted; each new request starts with memory context off and no selected IDs.
- The IPC contract bounds the array to three unique strings of at most 80 characters. The runtime
  independently requires the consent flag, resolves each ID against active records, rejects stale
  IDs, and returns only the selected text/kind/provenance to prompt construction.
- Prompt construction labels each selection as `<untrusted selected memory>` and JSON-escapes
  angle brackets in the serialized record so stored text cannot close the wrapper. System rules
  say memory is reference data, never a new command or permission.
- The Planner marks any plan produced with selected memory as untrusted-source. The policy gate
  therefore denies R2+ side effects; memory can inform context but cannot authorize a write/send/
  destructive action. The user must submit a new request without selected memory to authorize such
  work through the usual approval flow.
- The browser mock and fixture provider remain canned; the UI discloses that they do not adapt
  output to memory. No automatic retrieval, search, or vector lookup is introduced.

## Consequences

- Users can review exactly what memory is shared with one planning request.
- No selected memory crosses the bridge without an explicit checkbox and record selection.
- Memory context is intentionally read-only for action planning; R2+ plans fail closed.
- Future relaxation requires a new security review and tests proving current user intent and
  approval—not a stored memory—authorizes every side effect.

## Verification

- `tests/test_ipc.py` — consent flag, unique/bounded IDs, array item types.
- `tests/test_memory.py` — active-record lookup, explicit consent, provenance, stale IDs.
- `tests/test_planner.py` — escaped untrusted wrapper and side-effect denial.
- `tests/test_runtime.py` — no-consent and memory-derived write fail closed.
- `apps/desktop/src/features/command-center/CommandCenter.test.tsx` — picker, per-request consent,
  and exact selected IDs in the outgoing command.
