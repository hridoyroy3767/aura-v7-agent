# AURA v7.4 — Bug Tracker (2026-12-19)

Severity: **CRITICAL > HIGH > MEDIUM > LOW**. Every row names the file and
function, the root cause, the required fix, the test that pins it, and the
verification result. Status values: OPEN · IN PROGRESS · FIXED · BY DESIGN.

---

## CRITICAL

### BUG-001 · VOICE-001 — packaged Gemini Live voice can never call PC tools — **FIXED (v7.5.0)**
- **File/function:** `apps/desktop/src-tauri/src/voice.rs` → `live_setup()`
  (`"tools": []`), `live_token_request()` (locks the setup via one-use
  `auth_tokens` + `fieldMask:""` on `BidiGenerateContentConstrained`).
- **Root cause:** the v1 credential-boundary milestone locked an audio-only
  setup. The planned follow-up (function declarations in the locked setup +
  webview `toolCall` forwarding) was never implemented.
- **Impact:** "মুখে বললে PC-র কাজ" was impossible in the installed app.
- **Fix (ADR-031):** the locked token setup now embeds the generated
  `contracts/voice_tools.json` (14 curated R0/R1 declarations, single source in
  `agent/gen_contracts.py`); the webview forwards `toolCall` to IPC `ToolInvoke`
  and answers `toolResponse`; the runtime gate stays untrusted (R2+ refused).
- **Verification (2026-12-19):** Rust tests pin the exact name set + locked
  content; vitest **119 passed** incl. 4 new bridge tests (round-trip, policy
  refusal, missing bridge, cancellation); Python **329 passed** (ToolInvoke
  R2/R5/unknown/args refusals covered in `test_v71.py`); `audit.sh` **90 passed**
  (boundary check re-pinned to the allow-list). Real-hardware voice acceptance
  on the user's laptop is the remaining checklist item.
- **Status:** FIXED.

## HIGH

### BUG-002 · VOICE-002 — webview has no tool-call handling — **FIXED (v7.5.0)**
- **File/function:** `apps/desktop/src/features/voice/use-live-voice.ts` →
  `socket.onmessage` (~line 259).
- **Root cause:** the handler covered audio parts + transcriptions only.
- **Fix:** `toolCall.functionCalls` run through `invokeTool` (VoicePanel wires
  `ipc_call`/`ToolInvoke`), answers `toolResponse` byte-compatible with the dev
  relay; failures become honest `ok:false` + `E_*` code; `toolCallCancellation`
  honoured; `🔧` action lines in the UI.
- **Verification:** 4 new vitest bridge tests (see BUG-001).
- **Status:** FIXED.

### BUG-003 · RELAY-001 — dev relay absent in packaged build; risk of false advertising
- **File/function:** `apps/desktop/src/lib/live-relay.server.ts` vs
  `apps/desktop/next.config.mjs` (`output: "export"`).
- **Root cause:** static export has no API routes; the relay is dev-only by
  construction. The packaged voice path is the native token path (BUG-001).
- **Required fix:** keep the UI's relay path dev-only (it already branches on
  `isTauri()`), state the boundary in user docs; do not count relay tool calls
  as packaged evidence.
- **Status:** BY DESIGN — documented (REPAIR_REPORT_BN.md, this tracker).

## MEDIUM

### BUG-004 · WIFI-001 — cannot list or join Wi-Fi networks
- **File/function:** `runtime/myagent/tools/radio.py` → `WindowsRadioBackend`.
- **Root cause:** only adapter on/off is implemented; no `netsh wlan` profile
  list/connect flow, no connection status detail.
- **Required fix:** add read-only `list_wifi_networks` (R0) + `connect_wifi`
  (R2, approval) using netsh with `shell=False` fixed argv; report errors
  honestly. Contract + model JSON + regen + tests.
- **Tests required:** fake-backend unit tests + Windows CI smoke.
- **Status:** **FIXED (v7.6)** — `list_wifi_networks` + `connect_wifi` (saved profiles
  only; passwords never enter the codebase); `tests/test_wifi_v76.py` 5/5 (fixture
  parsers, fail-loud, executor routing, local intents). Windows-laptop smoke still owed.

### BUG-005 · REC-001 — no recording indicator / early stop
- **File/function:** `runtime/myagent/tools/screen.py` → `record_screen`;
  `apps/desktop/src/features/dashboard/HomeChat.tsx`.
- **Root cause:** recording is a blocking, bounded call; the UI has no
  progress state and no stop control.
- **Required fix:** at minimum a visible "রেকর্ডিং চলছে" state in chat while the
  task runs; optional early-stop via the existing task-cancel path.
- **Status:** **FIXED (v7.6 + v7.8)** — visible "⏺️ রেকর্ডিং চলছে…" state AND the
  "⏹️ থামাও" stop button (desktop-host stop marker — works even while the runtime is
  recording; the recorder reports actual seconds + `stopped_early`). `test_v78_automation.py`.

### BUG-006 · SCREEN-UI-001 — screenshot image never shown in chat
- **File/function:** `HomeChat.tsx` → `composeReply` (path text only).
- **Root cause:** no `<img>` rendering of AURA_HOME screenshots.
- **Required fix:** render the saved PNG inline (it is a local file under
  AURA_HOME; load via the Tauri asset protocol or a byte-read invoke).
- **Status:** **FIXED (v7.6)** — inline `<img>` via `convertFileSrc` (HomeChat.test).

### BUG-007 · LOC-001 — no saved default weather location ("Khulna")
- **File/function:** `runtime/myagent/tools/weather.py`,
  `features/settings/`.
- **Root cause:** location is per-request or IP-auto; no user setting.
- **Required fix:** persist `default_location` in the runtime config, edit in
  Settings, use it when `get_weather` omits location.
- **Status:** OPEN.

### BUG-008 · OCR-001 — OCR silently absent
- **File/function:** `runtime/myagent/wiring.py` → `build_extractor`
  (`report.ocr = False`).
- **Root cause:** no OCR engine packaged; extraction degrades.
- **Required fix:** honest matrix entry (OCR NOT TESTED/ABSENT) and, if
  wanted, a Windows OCR (Windows.Media.Ocr) backend later; `explain_screenshot`
  already covers "understand the screen".
- **Status:** BY DESIGN — documented.

## LOW

### BUG-009 · AUDIT-001 — stale audit contract check — **FIXED**
- **File:** `audit.sh` (root). Was hard-coded `14 verbs`; now dynamic
  model↔contract comparison + smarter unsafe-shell scan + SKIP without
  node_modules. Source: user repair package. **Verified: 88 passed, 0 failed,
  3 skipped.**

### BUG-010 · DOC-001 — v7.1 plan without a historical banner — **FIXED**
- **File:** `AURA_V7_1_IMPLEMENTATION_PLAN.md`. Adopted the banner from the
  repair package so its obsolete gap table is never read as current status.

---

## Regression rule
Every fix lands with a regression test (development rule 12). Fixed rows keep
their verification evidence in `FINAL_RELEASE_REPORT.md` when the release
phase closes.
