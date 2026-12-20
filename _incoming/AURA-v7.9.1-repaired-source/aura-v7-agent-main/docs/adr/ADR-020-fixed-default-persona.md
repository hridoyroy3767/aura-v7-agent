# ADR-020: Bounded persona profiles change style, not authority

- **Status:** Accepted
- **Date:** 2026-12-13 (updated 2026-12-13)

## Context

AURA's planning prompt needs a consistent, useful communication style. Persona behavior must not
become a route for changing tool access, weakening policy, or importing remembered/untrusted text.
The repository's memory policy also explicitly prohibits automatic memory injection into plans.

## Decision

`orchestration/persona.py` contains three reviewed, immutable profiles: `friendly_clear` (the
default), `concise`, and `detailed`. Each has Bangla and English text and affects phrasing only.
The desktop Command Center offers a Bengali selector and stores only the selected profile ID in
local storage. `UserCommand.persona_id` is optional and restricted to those three enum values by
the generated IPC contract and frontend validator. The runtime resolves the ID against the same
fixed profile set; unknown IDs fail closed.

`build_messages()` appends the selected static style instruction and explicitly states that it
cannot change safety rules, permissions, or tool limits. Persona text is never accepted from IPC,
user memory, filesystem contents, or untrusted page/OCR text. The Planner, policy gate, and available
tool list are unchanged. In MOCK mode, canned demo responses do not change with the selection.

## Consequences

- Users can select a bounded response style; no arbitrary prompt editor exists.
- The setting persists locally in the desktop webview. It is not synced or stored in the database.
- Persona selection cannot grant permissions or add capabilities; the policy engine remains
authoritative.
- No memory retrieval or planner injection is introduced.

## Verification

- `tests/test_planner.py` — static profile selection and unknown-profile rejection.
- `tests/test_ipc.py` — IPC enum accepts reviewed keys and rejects arbitrary text.
- `apps/desktop/src/lib/persona.test.ts` — local setting uses only reviewed IDs.
- `apps/desktop/src/features/command-center/CommandCenter.test.tsx` — selector persists and sends
  only the selected ID.
