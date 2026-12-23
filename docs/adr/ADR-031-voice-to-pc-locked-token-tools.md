# ADR-031 — Packaged voice-to-PC: curated tools inside the locked token

**Status:** Accepted · 2026-12-19 · v7.5.0

## Context

The packaged native Gemini Live path (`voice.rs`) mints a one-use token whose
entire setup is locked by Google's AuthToken service — a deliberate credential
boundary: the long key never reaches the webview. But v1 locked `"tools": []`,
so a packaged voice session could never call a PC tool (BUG-001/002 — the
master prompt's P0). The dev relay proved the model side: 14 curated R0/R1
declarations, `toolCall` frames executed through the runtime's `ToolInvoke`
bridge (untrusted path — R0/R1 only, R2+ refused with a spoken reason).

## Decision

**Declare the same curated allow-list inside the locked setup.** The security
boundary does not move; its content gets a capability:

1. **Single source:** `agent/gen_contracts.py` owns the 14 declarations and
   generates `contracts/voice_tools.json` (Rust `include_str!`) and
   `apps/desktop/src/lib/voice-tools.json` (the TS relay now imports it instead
   of a hand-written const). Generation fails loudly if a declared name is
   missing from the contract or is R0/R1-exempt (CONFIRM/DENY verb).
2. **Rust (`voice.rs`):** `live_setup()` embeds
   `tools: [{functionDeclarations: …}]`; the system prompt becomes the relay's
   a proven human-tone prompt with the honesty rules ("never claim a tool did
   something it did not do", "actions that need approval are not part of this voice
   session"). The token
   is still one-use (`uses: 1`), still fully locked (`fieldMask: ""`), still
   the Constrained endpoint. Rust tests pin the exact 14-name set and that the
   locked content equals the generated file.
3. **Webview (`use-live-voice.ts`):** `toolCall.functionCalls` run through an
   injected `invokeTool` (VoicePanel wires it to `ipc_call`/`ToolInvoke`); the
   answer is `toolResponse.functionResponses[{id, name, response:{output}}]` —
   byte-compatible with the relay's proven frames. Failures (policy refusal,
   missing bridge, runtime error) become honest `ok:false` outputs with the
   `E_*` code; `toolCallCancellation` is honoured; the UI shows a `🔧 verb —
   a done/failed line per action.

## Why this preserves every safety property

- **The webview cannot widen the surface** — the setup is locked at mint time
  by the trusted Rust host; the declarations are compile-time embedded.
- **Audio input is untrusted** — even a prompt-injected speaker can only reach
  R0/R1 verbs; every call re-enters `handle_tool_invoke`'s contract check +
  `decide(untrusted_source=True)`; R2/R4 need a visible approval card in the
  typed/chat flow and `run_shell` stays deny-only.
- **No fake success** — the runtime returns `ok:false` / `E_*` and the prompt
  forbids claiming work that did not happen.

## Consequences

- "tell me the wifi status", "open Chrome", "play a song", "tell me the weather" now work
  spoken, in the installed app, with the same gate as typed commands.
- Approval-gated actions (Wi-Fi toggle, recording, explain_screenshot) are
  intentionally NOT in the voice set; the model says so and asks the user to
  use the app — by design, until a card-surfacing channel exists for voice.
- `audit.sh`'s boundary check now pins the new invariant (generated list ==
  locked setup, R0/R1 only, copies identical).
