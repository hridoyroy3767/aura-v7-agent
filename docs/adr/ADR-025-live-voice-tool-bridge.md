# ADR-025: Live voice reaches the desktop through one untrusted `ToolInvoke` op

- **Status:** Accepted (development relay; packaged relay still gated by ADR-022/024)
- **Date:** 2026-12-18

## Context

The Phase 0 audit found the live voice session explicitly tool-less: the relay's setup
declared no `functionDeclarations`, and any `toolCall` from Gemini was failed with
"disabled in voice-only mode". The user's directive ("ভয়েসকে কাজে লাগাও") requires the
voice path to *do* things — launch apps, read/set volume, open Settings, search the web —
without opening a second, looser policy path into the runtime.

## Decision

- The relay declares a **curated subset** of the contract's verbs as Gemini Live
  function declarations: `open_app`, `set_volume`, `get_volume`, `set_mute`,
  `get_system_status`, `open_url`, `open_windows_settings`, `search_web`,
  `get_latest_news` — all R0/R1. Nothing R2+ (clicks, typing, radios, sends, writes)
  is declared.
  **Amended 2026-12-18 (v7.1.1):** the contract grew to 30 verbs with `open_url`
  (open a website in the default browser — the YouTube request), so the declaration
  list grew with it; the R0/R1-only rule is unchanged.
- A model `toolCall` is translated by the relay into the new IPC op **`ToolInvoke`**
  (`{verb, args}`), POSTed to the runtime's own bridge with the session token — the
  same envelope, schema validation and policy engine as every other op.
- The runtime treats every `ToolInvoke` as **`untrusted_source=True`**: contract check
  first, jsonschema on the args, then `PolicyEngine.decide`. R0/R1 execute; R2+ is
  refused with `E_UNTRUSTED_INSTRUCTION`. **No approval is ever minted on this path** —
  a person talking to the assistant is not a person clicking "yes" on a card.
- Failures return `{ok: false, error}` to the model so it can *say* what failed; the
  relay also emits a synthetic `app.tool` event for the UI. The raw model `toolCall`
  is never echoed to the browser.
- `run_shell` stays prohibited everywhere; it is not in the declarations and the
  policy refuses it even if somehow called.

## Consequences

- One bridge, one gate: voice cannot bypass approvals, path allow-lists, or schema
  checks, because it uses the identical `decide()` every other caller uses.
- The voice vocabulary is intentionally smaller than the contract; widening it is a
  one-line declaration change **plus** a policy check — never a relay-only change.
- A live provider call still requires `GEMINI_API_KEY` + a configured runtime; without
  them tools fail loudly (`E_RUNTIME_DOWN`), which the model reports as speech.

## Verification

- `tests/test_v71.py` — R0 executes with evidence, R2/R5/malformed args refused with
  the exact codes, tool failures returned as `{ok:false, error}`.
- `apps/desktop/src/lib/live-relay.server.test.ts` — declaration list (8 names, no
  `run_shell`/`click_at`), `toolCall → ToolInvoke` envelope shape, `toolResponse`
  upstream, `app.tool` to the client, server key never exposed.
- `contracts/ipc.schema.json` (10 ops) generated from the model by `gen_contracts.py`;
  `audit.sh` tool-count check is model-driven.
