# ADR-017 — Session context is bounded, encrypted, and trust-preserving

**Status:** accepted · implemented in `orchestration/session.py`, `storage/db.py`,
`Planner`, `Runtime`, and the command-centre transport

## Context

The runtime created a session row and encrypted each user turn, but did not reuse earlier turns
when planning the next request. Adding history without provenance would create a more serious
problem: a page/OCR/event payload once marked untrusted could be replayed later as ordinary user
instructions.

## Decision

- Add schema v2 `turns.trusted`. New turns set it explicitly. Existing v1 rows have unknown
  provenance and migrate with `trusted=0` (fail closed), not a guessed trusted default.
- `SessionManager` fetches at most 50 most recent turns for one session and applies a deterministic
  UTF-8-byte token estimate against a 4096-token context budget. Recent turns win; old context is
  dropped first. Summaries are capped and always emitted as untrusted context.
- Runtime captures history **before** inserting the current request, then passes the context into
  the planner. The allocated session ID is returned; the UI reuses it for subsequent requests in
  the current app session.
- Historical untrusted turns are wrapped as untrusted user content in the prompt and taint new
  plan steps at the policy decision call. They are never promoted to a system instruction by
  replay.
- Session IDs include random suffixes. A same-millisecond session-creation collision observed
  during testing is thereby avoided.

## Consequences

- `tests/test_session.py` covers budget/turn caps, session isolation, trust round-trip, bounded
  untrusted summaries, cursors, and migration of legacy turns as untrusted. Runtime integration
  proves session context is reused and the UI receives the ID. Planner tests prove tainted history
  denies a new side effect.
- The estimate bounds **history context**, not the provider's fixed system prompt or tool schema.
  It is a deterministic budget estimate, not a tokenizer guarantee.
- A session containing an old untrusted turn may block side effects until the user starts a new
  session; this is deliberately conservative. The UI's session ID is held in memory and is lost
  on reload; persistent session selection/reset UI is not part of this slice.

## What would force a revisit

A tokenizer/model-specific context budget should replace the UTF-8 estimate once provider model
configuration is available. Any policy that lets selected untrusted history inform an action
must retain per-turn provenance and explicitly distinguish quoted data from user-authored intent.
