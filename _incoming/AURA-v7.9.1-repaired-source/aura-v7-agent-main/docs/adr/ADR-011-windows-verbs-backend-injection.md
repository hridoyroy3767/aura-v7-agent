# ADR-011 — Windows verbs take an injected backend, and fail loudly without one

**Status:** accepted (2026-12-13)

**Context.** The contract declares 14 verbs. Five of them (`click_element`, `set_value`,
`capture_window`, `draft_message`, `send_message`) plus `set_volume` were stubs raising
`E_TOOL_FAILED`. Writing their *logic* needs no Windows; running the *OS calls* does. Conflating
the two is how a codebase ends up claiming "UIA works" on the strength of a comment.

**Decision.**

1. The decision logic lives in ordinary Python and is tested here: element lookup by accessible
   name, foreground check, password-field refusal, read-back verification, the session-token
   gate on capture, the draft→approve→send sequence, single-use drafts.
2. The OS calls sit behind a one-method interface per subsystem (`UiaBackend`, `CaptureBackend`,
   `OutboundBackend`, a volume callable). `pywinauto`/`mss`/`pycaw` implementations exist, are
   import-guarded, and raise `E_TOOL_FAILED` when their library is absent.
3. With no backend injected, every one of these verbs raises `E_TOOL_FAILED` naming what is
   missing. None of them returns a fabricated success.

**Consequences.**

- 29 new tests drive the real code against deterministic in-memory backends; they would fail
  today if the logic were wrong, and they would not catch a pywinauto API misuse — that is the
  boundary, stated in the test module's docstring.
- Two contract wrinkles had to be resolved in the policy layer, not in the verbs:
  `approval_token` and `session_token` are *required* by the arg schemas but are minted at
  execution time. `fill_slots()` inserts a placeholder for the schema and `canonical_args()`
  excludes the slots from the payload hash, so a live secret is never hashed and a caller's
  token is always overwritten by the runtime's own.
- `handle_confirm` previously let a tool failure escape as an exception; an approved action that
  fails now lands in `FAILED` with its code (test: `test_send_message_plan_without_a_real_draft…`).

**What would force a revisit.** A second transport per channel (e.g. Gmail API *and* SMTP both
live) — `OutboundBackend` would grow from one method to a registry keyed by transport name.
