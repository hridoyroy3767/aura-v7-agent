# ADR-022: Live voice uses the existing Gemini provider directly

- **Status:** Accepted (development implementation; production relay not packaged).
  **Amended 2026-12-18:** the "no tools are configured or forwarded" clause is
  superseded by ADR-025 — a curated R0/R1 tool set now flows through the `ToolInvoke`
  IPC op under the same policy gate.
- **Date:** 2026-12-13

## Context

The user supplied an AURA reference project to guide voice feature design and interaction. The
reference implementation's gateway/provider is not a requirement for this app. The desktop already
has a Gemini text adapter configured with `GEMINI_API_KEY`; adopting another provider gateway would
add an unnecessary service and credential.

## Decision

- Borrow the reference UI flow (explicit microphone consent, live transcript, mute/stop, status) but
  connect the Vite development relay directly to Google's Gemini Live WebSocket API.
- Reuse `GEMINI_API_KEY` from the server environment. It is never returned to the browser, exposed
  in the status endpoint, or included in browser code. `GEMINI_LIVE_MODEL` optionally overrides the
  default `gemini-3.8-live`.
- The Vite server owns the session setup/instructions. The browser sends bounded 16 kHz PCM realtime
  input and receives Gemini's 24 kHz audio/transcript events. No tools are configured or forwarded;
  unexpected tool calls are rejected. This feature is conversation-only and cannot run desktop
  actions.
- Require explicit consent before requesting microphone access. Show a privacy/cost disclosure for
  audio/transcript transmission to Google Gemini API. Enforce same-origin WebSocket upgrades, a
  bounded payload, and at most one concurrent development session.
- Keep the feature disabled in packaged Tauri until a reviewed production relay/sidecar and secret
  management path are implemented.

## Consequences

- The app uses its existing Gemini provider key instead of Lovable Gateway; no gateway SDK is
  required.
- A real voice call requires a Gemini API key and a Live API model enabled for that key and may
  incur Google API usage charges.
- The UI and relay boundaries are tested, but a real provider call cannot be claimed verified until
  a server key is configured and a live smoke test is run.
- Packaged Tauri remains out of scope for this development-only relay.

## Verification

- `apps/desktop/src/lib/live-relay.server.test.ts` — same-origin policy, server-only key, relay-owned
  setup, audio forwarding, no tools, malformed input handling.
- `apps/desktop/src/features/voice/VoicePanel.test.tsx` — explicit consent and key availability UI.
- `apps/desktop` typecheck, tests, and production static build.
- `audit.sh` — key boundary, origin/payload/session limits, no-tool policy, and voice UI disclosure.
