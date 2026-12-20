# ADR-013 — perception outputs one untrusted type, and the input router is the only redactor

**Status:** accepted (2026-12-13)

**Context.** P6 has three nodes with sharp notes in the contract:

- `ocrctx` — "UIA ট্রি থাকলে টেক্সটের চেয়ে সেটাই প্রাধান্য পায়", and the output must carry
  `trust: untrusted`;
- `router` — size limits (8 KB text, 2 images), **PII redaction here and only here**, and a
  prompt-injection scan that flags `ignore previous` / `system:`;
- `eventsin` — "কোনো কিলগার নয় — কোডে hook নেই", opt-in, throttled, user can see and erase history.

**Decision.**

1. `perception/ocr.py` produces exactly one type, `RawInput`, whose `trust` field is
   `init=False` and always `"untrusted"`. There is no constructor argument that yields a
   trusted perception output — the type system, not a code review, enforces the boundary.
   A UI tree wins over OCR mechanically: if the tree has any node, the OCR backend is never
   called (test asserts `ocr.calls == 0`). Password-field values are scrubbed from the tree
   before it becomes text.
2. `orchestration/input_router.py` is the only redactor. PII (email, phone, Luhn-valid card,
   IBAN, 10/17-digit national id, IPv4) becomes a numbered typed placeholder — the same value
   twice gets the same placeholder — while injection *signals* are kept verbatim and flagged.
   The scan runs on the redacted text, because that is what the model will actually see.
3. Size is checked on UTF-8 **bytes** before redaction, so redaction cannot be a way to
   smuggle an oversized payload past the limit.
4. `perception/events.py` has a closed `EVENT_KINDS` tuple with no key event in it: a
   keystroke cannot be expressed, not merely not emitted. `opt_in=False` is the default and
   `poll()` raises without it; `forget()` and `opt_out()` erase the bounded ring buffer.
5. `IntakeFrame` is the inbound raw-data op, wired in `Runtime.handle_intake`: base64 → bytes → source-appropriate extraction → the
   router → a traced `AgentRequest`, bounded to the latest 20. With `source: screen` and no
   OCR backend or UI tree, it raises `E_TOOL_FAILED` rather than describing a screen it
   cannot see.
6. The HUD (`apps/desktop/src/features/screen/ScreenHud.tsx`) shows scope, a pause switch that
   stops frames, and the redaction/flag counts the runtime returned.

**Consequences.**
- 29 tests in `tests/test_perception_p6.py`; total suite 143.
- `audit.sh` fails the build if a keystroke hook shape appears in the runtime, if perception
  trust becomes a constructor parameter, or if an inbound IPC op loses its handler.
- Not built here: Windows OCR / PaddleOCR / UIA-tree providers (import-guarded backends), the
  voice path (STT), and OS event sources. `IntakeFrame` accepts a voice *transcript* frame and
  refuses a raw audio frame with `E_TOOL_FAILED`.

**What would force a revisit.** A second redaction site (e.g. a provider adapter that must
redact before sending) would break the "one filter" rule; the answer is to pass the
`AgentRequest`, not to add a redactor.
