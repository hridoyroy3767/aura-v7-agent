# ADR-010 — a dev runtime bridge instead of trusting a mock

**Status:** accepted (2026-12-13)
**Context.** The React UI (P1) was verified only against an in-browser mock. A mock that
duplicates the policy can drift from it, and a UI proven only against a fake proves nothing
about the gate it is supposed to expose. There is no Tauri host and no WebView2 in the build
sandbox, so the shipped transport (`invoke('ipc_call')` → named pipe) cannot be exercised here.

**Decision.** Add `runtime/myagent/api/devserver.py`: the same `Bridge`, `PolicyEngine`,
`Executor` and `Store` the app uses, wired to a throwaway sandbox directory, exposing

1. the normal Unix socket (`$AURA_HOME/runtime.sock`) — used by `scripts/dev_bridge_check.py`;
2. an optional **loopback-only** HTTP face (`--http-port`, default off) that the Vite dev
   server proxies `/ipc` and `/session-token` to.

The UI gains `src/lib/runtime.ts`. It is active only when `import.meta.env.DEV` is true and a
runtime answers; otherwise `App.tsx` falls back to `src/lib/mock.ts` with a visible `MOCK` chip.

**Consequences.**
- The dev UI now drives a real plan, a real gate, a real approval mint and a real write; the
  evidence panel shows the sha256 the executor computed.
- `GET /session-token` on loopback exposes the session token. Accepted for a dev-only process
  that never binds `0.0.0.0`, never runs without the flag, and is absent from production builds.
- `require_payload_fields()` was added to `api/ipc.py`: the envelope schema was enforced, the
  per-op payload was not, so `{"text":"x","lang":"bn","sudo":true}` reached the handler.
- Two bugs found only by this wiring: the `expires_at` s/ms mismatch (fixed in `expiresAtMs`),
  and the Tauri reject path returning a bare code that the UI would have rendered as a sentence.
- Still unproven here: the Tauri window, the Windows named pipe, a compiled Rust host.
