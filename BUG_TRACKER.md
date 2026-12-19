# AURA v7.4 — Bug Tracker (2026-12-19)

Severity: **CRITICAL > HIGH > MEDIUM > LOW**. Every row names the file and
function, the root cause, the required fix, the test that pins it, and the
verification result. Status values: OPEN · IN PROGRESS · FIXED · BY DESIGN.

---

## CRITICAL

### BUG-001 · VOICE-001 — packaged Gemini Live voice can never call PC tools
- **File/function:** `apps/desktop/src-tauri/src/voice.rs` → `live_setup()`
  (`"tools": []`), `live_token_request()` (locks the setup via one-use
  `auth_tokens` + `fieldMask:""` on `BidiGenerateContentConstrained`).
- **Root cause:** the v1 credential-boundary milestone locked an audio-only
  setup. The planned follow-up (function declarations in the locked setup +
  webview `toolCall` forwarding) was never implemented.
- **Impact:** "মুখে বললে PC-র কাজ" is impossible in the installed app; the model
  itself is instructed "কোনো tool বা computer action চালানোর ক্ষমতা নেই".
- **Required fix:** mint the token with an exact, curated function-declaration
  set (the R0/R1 voice allow-list, generated from the contract), keep the setup
  locked, forward `toolCall` frames to IPC `ToolInvoke`
  (`runtime.py::handle_tool_invoke` — already R0/R1-only, R2+ refused), return
  `toolResponse`, and speak the outcome. Update the Rust tests that pin
  `tools: []` to pin the exact allow-list instead.
- **Tests required:** Rust unit tests (declaration set == allow-list; setup
  still locked/single-use); TS native tests (toolCall frame → invoke →
  toolResponse); Python test (`handle_tool_invoke` refuses R2 + unknown verbs);
  Windows CI e2e.
- **Verification:** TODO — implementation in the next phase.
- **Status:** OPEN (P0, next phase).

## HIGH

### BUG-002 · VOICE-002 — webview has no tool-call handling
- **File/function:** `apps/desktop/src/features/voice/use-live-voice.ts` →
  `socket.onmessage` (~line 259).
- **Root cause:** the handler covers audio parts + transcriptions only;
  `toolCall`/`toolCallCancellation` frames would be silently dropped and the
  session would hang waiting for `toolResponse`.
- **Required fix:** on `toolCall`: invoke `ToolInvoke` per function call,
  reply `toolResponse` (functionResponse), surface errors as spoken failures
  (`ok:false`), never fabricate success. Handle cancellation + timeout.
- **Tests required:** native vitest frames (happy path, policy refusal,
  timeout, cancellation).
- **Verification:** TODO with BUG-001.
- **Status:** OPEN (P0).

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
- **Status:** OPEN.

### BUG-005 · REC-001 — no recording indicator / early stop
- **File/function:** `runtime/myagent/tools/screen.py` → `record_screen`;
  `apps/desktop/src/features/dashboard/HomeChat.tsx`.
- **Root cause:** recording is a blocking, bounded call; the UI has no
  progress state and no stop control.
- **Required fix:** at minimum a visible "রেকর্ডিং চলছে" state in chat while the
  task runs; optional early-stop via the existing task-cancel path.
- **Status:** OPEN.

### BUG-006 · SCREEN-UI-001 — screenshot image never shown in chat
- **File/function:** `HomeChat.tsx` → `composeReply` (path text only).
- **Root cause:** no `<img>` rendering of AURA_HOME screenshots.
- **Required fix:** render the saved PNG inline (it is a local file under
  AURA_HOME; load via the Tauri asset protocol or a byte-read invoke).
- **Status:** OPEN.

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
