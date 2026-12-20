# AURA v7.4 — Deep Audit Report (2026-12-19)

**Scope:** full repository at `d7e98fc` (v7.4.0) + the user-supplied
`AURA-v7.4-repaired-source.zip` (Dropbox, 29 442 388 B, 458 entries) diffed
against it. The ZIP equals the repository except for three files — a repaired
`audit.sh`, a historical-warning banner on `AURA_V7_1_IMPLEMENTATION_PLAN.md`,
and `REPAIR_REPORT_BN.md` — all three **adopted** in this audit commit.

**Method:** source inspection of every layer (Python runtime, Rust/Tauri host,
React frontend, IPC, workflows), diff of the repair package, and a fresh
evidence run (below). Nothing is marked complete for existing merely because a
module exists — every claim carries a test result or a named gap.

## Fresh evidence (this environment, 2026-12-19)

| Check | Result |
|---|---|
| `python -m pytest tests/ -m "not real_browser"` | **328 passed, 8 skipped, 1 deselected** (the deselected test is the real-Playwright browser E2E, which needs a Chromium download) |
| `bash audit.sh` (repaired version) | **88 passed, 0 failed, 3 skipped** |
| `python scripts/smoke_e2e.py` | **PASS** — 6 pipeline checks incl. `run_shell` denied with no approval |
| `python scripts/dev_bridge_check.py` | **PASS** — 11/11 real-socket checks |
| `npm run typecheck` | clean |
| `npx vitest run` | **115 passed (19 files)** |
| `npm run build` | ok — css 104.54 kB, js 269.00 kB |
| `npm audit` | 0 vulnerabilities |
| Rust unit tests (policy/voice/sidecar) | compiled+run by CI on Windows (MSVC job green on PR #37); no cargo toolchain in this sandbox |

## System map (as found)

- **Rust/Tauri host** (`apps/desktop/src-tauri/src/`): `sidecar.rs` spawns and
  self-heals the Python runtime (safe-mode slow retry + forced `restart()`),
  `transport.rs` speaks the named-pipe IPC, `voice.rs` mints one-use Gemini Live
  tokens from a keyring-stored key, `provider_credentials.rs` holds secrets.
- **Python runtime** (`runtime/myagent/`): `orchestration/planner.py`
  (local-intents-first + model planner), `policy/policy.py` (R0–R5 registry,
  approval tokens, slot filling), `tools/executor.py` (37 contract verbs, 36
  registered; `run_shell` is deny-only), `providers/router.py` (Gemini → Grok
  fallback, `describe_image` for R2 vision), `runtime.py` (`handle_command`,
  `handle_tool_invoke` voice bridge), memory (`storage/db.py` SQLite/FTS5,
  `memory_manager`), screen (`tools/screen.py` mp4/GIF capture), weather,
  radio, status, contacts, messaging, browser/tabview.
- **Frontend** (`apps/desktop/src/`): `HomeChat` (typed commands + approval
  cards), `features/voice/` (native Gemini Live via `use-live-voice.ts` +
  dev relay fallback), `features/memory/MemoryExplorer` (search/export/delete
  with consent), `features/screen`, `features/settings`, `features/approval`.
- **Contracts:** `review_assets/AURA_v7_model.json` (37 verbs) →
  `agent/gen_contracts.py` → `contracts/tools.schema.json` +
  `permission_matrix.md`; TOOLS table is checked against the contract at import
  time; `audit.sh` now verifies model↔contract equality dynamically.

## Findings (full detail and tracking in `BUG_TRACKER.md`)

### CRITICAL
- **VOICE-001 — packaged voice is tool-free.** `voice.rs::live_setup()` sends
  `"tools": []` and the one-use auth token locks that setup
  (`BidiGenerateContentConstrained`); the model in a packaged session therefore
  can never issue a tool call. The receiving side exists and is tested —
  `runtime.py::handle_tool_invoke` (untrusted path: contract check + R0/R1
  only, R2+ refused with a spoken reason) and IPC op `ToolInvoke`
  (`src/lib/ipc.ts`) — but nothing feeds it. This is the master prompt's P0.
  Root cause: the v1 credential-boundary milestone deliberately shipped an
  audio-only locked setup; the planned follow-up wiring was never built.

### HIGH
- **VOICE-002 — the webview ignores `toolCall` frames.**
  `use-live-voice.ts` `socket.onmessage` handles audio parts and transcripts
  only; there is no tool-call handling or `toolResponse` reply path. Fixing
  VOICE-001 without this would still fail.
- **RELAY-001 — the dev voice relay cannot exist in the packaged build.**
  `live-relay.server.ts` is a Next.js API route while `next.config.mjs` sets
  `output: "export"`; the packaged static app has no server routes. The
  packaged voice path is the native one (VOICE-001). The UI must keep treating
  the relay as a dev-only surface and the docs must not advertise relay tool
  behaviour in packaged installs (the repaired `REPAIR_REPORT_BN.md` states
  this correctly).

### MEDIUM
- **WIFI-001 — Wi-Fi is a radio switch, not a connection manager.**
  `tools/radio.py` toggles the adapter; "list available networks" and
  "connect to a selected network (profile)" are not implemented anywhere
  (netsh wlan profile flow absent).
- **REC-001 — recording has no stop/pause control or live indicator.**
  `screen.py::record_screen` is bounded (2–120 s) and approval-gated, but the
  UI shows no "recording in progress" indicator and there is no early stop.
- **SCREEN-UI-001 — screenshots are returned as paths, not shown in chat.**
  `HomeChat.composeReply` prints the file path; the image itself is never
  rendered.
- **LOC-001 — no configured default location.** `get_weather` takes a
  location or auto-detects by IP; a saved user setting ("Khulna") editable in
  Settings does not exist.
- **OCR-001 — OCR is degraded to off** (`wiring.build_extractor`: `report.ocr
  = False` — no engine installed). Screen understanding is covered by the
  R2 `explain_screenshot` vision verb instead; the matrix must not claim OCR.

### LOW
- **DOC-001 — stale v7.1 plan could be mistaken for status** — fixed by the
  adopted historical-snapshot banner.
- **AUDIT-001 — root `audit.sh` hard-coded a 14-verb contract check** — fixed
  by adopting the repaired `audit.sh` (dynamic model↔contract check; SKIP when
  node_modules missing).

## Security posture (see `SECURITY_AUDIT_REPORT.md`)

The approval/policy architecture is intact and enforced in code and tests:
R0/R1 auto-run, R2/R4 approval cards, R5 (`run_shell`) deny-only; untrusted
input (voice, page text, OCR) can never author R2+; secrets live in the OS
credential store and are redacted; recordings/screenshots stay under AURA_HOME.
The voice-to-tool design (next phase) must preserve all of it — the plan is to
declare exactly the curated R0/R1 voice verbs inside the **locked** token
setup, so the webview still cannot widen the tool surface, and every call
re-enters the same policy gate through `handle_tool_invoke`.

## Honest product boundaries (carried from the repair package)

37 contract verbs ≠ unrestricted Windows control · no wake word · live voice
needs mic consent + a configured provider key · screen capture is
request-driven (no hidden monitoring) · recording is bounded + approval-gated ·
memory does not silently auto-trust every statement · `open_url` uses the
system browser unless `managed:true` opens the Aura browser (separate profile,
never the user's Chrome profile).
