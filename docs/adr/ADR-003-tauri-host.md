# ADR-003 — Tauri + Rust হোস্ট, Electron নয়

**Status:** accepted · **Lock:** soft · **Owner:** architect (P0)

## Context

Installer size, memory floor and OS integration. A 150 MB Electron shell for a 40 MB installer target is a contradiction.

## Decision

Tauri 2 with a Rust host process; React 18 + TypeScript + Vite for the UI. Not Electron, not Flutter, not a Python GUI.

## Consequences

- The host is Rust, so the IPC and the sidecar supervision are compiled and typed.
- UI work is plain web work, which is where the design system lives.
- A Windows-only build chain is required to produce the installer.

## What is in the repository now

- `src-tauri/src/bridge.rs::ipc_call` is the single door the webview uses (`invoke('ipc_call',
  { op, payload })`); it rebuilds the envelope with the host's own token and never trusts a
  page-supplied one. **Parse-checked, not compiled** — see the sandbox limits in STATUS.md.

- code: `apps/desktop/ (P1)`
- test: `P1 gate: app starts with the runtime down and still shows a usable shell`

## What would force a revisit

Only if Tauri cannot deliver a required OS integration (e.g. a needed WinRT API) — and then the replacement must be argued, not assumed.
