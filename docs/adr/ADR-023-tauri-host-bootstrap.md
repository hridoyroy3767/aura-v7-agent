# ADR-023: Restore the Tauri host build scaffold before production voice packaging

- **Status:** In progress — authenticated sidecar handoff implemented; native build/E2E pending
- **Date:** 2026-12-13

## Context

The live voice panel currently works only in the Vite development preview. A production Tauri voice
relay depends on a working native host entrypoint, a Tauri v2 config, a built frontend, and a
server-side credential path. Inspection found that `src-tauri/Cargo.toml` declared a library crate,
but `src-tauri/src/lib.rs`, `build.rs`, and `tauri.conf.json` were absent.

## Decision and work started

- Add the standard Tauri v2 library entrypoint and small binary entrypoint.
- Add `build.rs` calling `tauri_build::build()` and a minimal Tauri config targeting Vite port 5180
  in development and the existing `dist/` output for builds.
- Restrict CSP connections to Tauri IPC and the Vite development origin; do not allow arbitrary
  localhost ports in the packaged app.
- Declare Rust 1.92 as the minimum because the selected current Tauri dependency set requires it.
- Do not add the Gemini key to webview storage or the installer. Production voice remains disabled
  until a native/local relay and an OS-backed credential path are implemented and reviewed.

## Verification status

- Config parses as JSON.
- First native `cargo check` exposed the missing crate entrypoint/config scaffold; these files are
  now added.
- Current sandbox has Rust 1.100.1. Linux native `cargo check` is blocked by absent GTK 3 system
  libraries. A Windows GNU cross-check was started, but did not complete within the command budget;
  no Windows build is claimed.
- Frontend typecheck, 51 desktop tests, and production static build pass independently.
- P1 handoff code now gives the Rust host a RuntimeClient for the same endpoint/token used by its
  sidecar; Python consumes that token, Windows has a current-user ACL named-pipe server, and calls
  run on Tauri's blocking pool with per-session serialization. Local preflight (2026-12-13):
  workflow YAML parsed; `cargo fmt --check` passed; desktop `npm run verify` passed (51 tests + build);
  IPC tests passed locally with the Windows-only pipe test skipped. GitHub Actions run #1 was then
  triggered by push on `main`; it reached `Verify runtime IPC contract and actual Windows named
  pipe` but hung during shutdown and was cancelled at the 45m04 job timeout. The log identified
  `NameError: name 'time' is not defined` in the pipe wake/shutdown path. Added `import time` to
  `runtime/myagent/api/server.py` and a cross-platform regression test for the deadline path; local
  IPC tests now pass (18 passed, 1 Windows-only skip). Native MSVC compile and actual pipe round-trip
  remain unverified until the fix is pushed and Windows run #2 completes.

## Next steps

1. Complete Windows-target host compilation on a runner with the Rust Windows target/toolchain.
2. Compile on a Windows MSVC runner; exercise named-pipe IPC, crash/restart, clean shutdown, and packaged sidecar path.
3. Add/verify OS credential storage and constrained Gemini ephemeral-token flow; package voice only
   after end-to-end Windows build, keyring, microphone, and live-call tests succeed.
