# ADR-024: Tauri voice uses OS credential storage and constrained one-use Gemini tokens

- **Status:** Code and simulated UI implemented; native build and live provider call not yet verified
- **Date:** 2026-12-13

## Decision

- In packaged Tauri, the user enters their own Gemini API key in a password field. Rust stores it only
  in the platform credential store via `keyring`; the UI never reads it back. The user may remove it.
  If the OS credential store is unavailable, voice setup fails closed; no plaintext file fallback.
- Before each call, the Tauri host reads the saved key and requests a one-use Gemini Live AuthToken
  over HTTPS. The browser receives only the short-lived token plus the WebSocket URL/setup needed to
  connect. The token is constrained to `gemini-3.8-live`, audio response/transcription, the reviewed
  conversation-only system instruction, and `tools: []`. An explicit empty `fieldMask` locks the
  complete setup so the webview cannot replace it. The API key does not enter the webview's WebSocket
  request.
- The browser connects directly to Google's constrained Live WebSocket endpoint for lower audio
  latency. Microphone consent is still required before creating the token or requesting microphone
  access. Audio/transcripts go to Google; no desktop command surface is configured.
- The development Vite mode continues using `GEMINI_API_KEY` from the Vite server environment and
  its same-origin local relay. Packaged Tauri uses the native credential/token flow instead.

## Rationale

Google's Live API supports short-lived ephemeral tokens for client-to-server WebSocket sessions and
lets the token lock a `BidiGenerateContentSetup`. Locking the complete setup means the client cannot
add tools or replace the system instructions. The token is single-use and the long-lived API key
stays native-side.

## Verification limits

- React typecheck/build and browser-preview behavior are verified.
- Rust source is formatted and Cargo metadata resolves, but native compilation is still blocked in
  this sandbox (Linux lacks GTK 3; Windows GNU cross-check is slow/incomplete).
- The actual OS keyring operation and Gemini AuthToken/Live WebSocket request have not been run with
  a real user key. Do not treat packaged Tauri voice as release-ready until Windows build, keyring
  smoke test, live call, deletion, token expiry, and microphone permission are tested.
