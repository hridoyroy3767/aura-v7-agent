# AURA v7.4 — Feature Completion Matrix (2026-12-19)

Rule (master prompt §2): a feature is **PASS** only with test/CI evidence, never
because a module exists. Evidence column names the actual test or artifact.
Legend: **PASS** · **PARTIAL** · **FAIL** · **NOT TESTED** (needs the user's
Windows laptop) · **NOT IMPLEMENTED**.

## 1. Conversation & interface

| Feature | Status | Evidence |
|---|---|---|
| Dedicated chat interface (typed commands) | PASS | `HomeChat.tsx` + 116 vitest; `smoke_e2e.py` 6/6 |
| Natural Bangla conversation | PASS | provider tests + dev relay transcripts; persona prompt packs |
| Natural English / mixed bn-en | PARTIAL | Runtime intent/planner tests exist; v7.9.1 now fixes UI language hints for Home Chat, Voice Panel and Command Center; new Vitest coverage added but not run in this offline host |
| Context-aware follow-ups (session memory) | PASS | `runtime.handle_command` history blocks; `test_runtime.py` context tests |
| Human tone, honest limits ("no fake success") | PASS | v7.3 voice-prompt tests; ToolInvoke returns `ok:false` on failure |
| Voice input/output — packaged (native Gemini Live) | PASS (tests; laptop pending) | `VoicePanel.native.test.tsx`, `use-live-voice.native.test.tsx`; credential flow tested |
| **Packaged direct voice tool calls (curated R0/R1)** | **PASS (tests+CI; laptop pending)** | Locked-token declarations + ToolInvoke bridge; direct tool-call path stays untrusted and refuses R2+ |
| **Voice transcript → reviewed command → R2 approval** | **IMPLEMENTED IN SOURCE; UI TEST NOT RUN LOCALLY** | v7.9.1: visible transcript requires a user click before entering normal UserCommand; R2+ still needs ApprovalCard; regression tests added |
| Voice tool calls — dev relay (15 curated tools) | PASS (dev only) | `live-relay.server.test.ts` 15 tools; `dev_bridge_check.py` 11/11 |
| Mic permission denial / reconnect / timeout handling | PASS | `use-live-voice.native.test.tsx` error-isolation suite |

## 2. Memory

| Feature | Status | Evidence |
|---|---|---|
| Conversation history persistence (SQLite/FTS5) | PASS | `storage/db.py`; restart-persistence tests |
| Searchable memory | PASS | `MemoryExplorer.test.tsx` (explicit search + consent) |
| Memory export (versioned JSON) | PASS | `MemoryExplorer.test.tsx` export suite |
| Memory delete with consent | PASS | `MemoryExplorer.test.tsx` delete-consent test |
| Memory edit | PASS | `MemoryExplorer.test.tsx` edit suite (form-fill, consent re-required, `action: edit`) — v7.6 |
| Selected-memory context injection | PASS | `select_for_context(consent=True)`; `test_runtime` memory-ids consent deny |
| **Auto memory recall + remember/forget by chat (v7.7)** | **PASS (tests; laptop pending)** | `test_memory_v77.py` 5/5: consented-only recall, phrase-gated writes (model cannot invent), R2 forget; untrusted input never recalls |
| No secrets in memory | PASS | redaction + deny-list tests (`google_api_key` etc.) |

## 3. Windows PC control

| Feature | Status | Evidence |
|---|---|---|
| Open applications (allow-list) | PASS | `apps.py` + `test_v7x` launcher tests |
| Close/switch/min-max/focus windows | PASS | `windows_uia.py`, `windows_input.py` verb tests (R2 cards) |
| Windows Settings pages (7 sections) | PASS | `open_windows_settings` section allow-list tests |
| Wi-Fi/Bluetooth adapter toggle (with approval) | PASS | `radio.py` R2 tests + policy matrix |
| Wi-Fi list networks / connect to network | PASS (tests; laptop pending) | `test_wifi_v76.py` 5/5; saved-profile join only (ADR-032) |
| System info (CPU/RAM/disk/battery/network/active window) | PASS | `status.py` + `test_v71` status tests |
| CPU usage / health trend | PARTIAL | snapshot status exists; no history/trend |

## 4. Browser

| Feature | Status | Evidence |
|---|---|---|
| Open system browser / Chrome | PASS | `open_url` (`start_uri`), evidence tests |
| Aura managed browser + tab text reading | PASS | `tabview.py` v7.4 tests (tab-ref, caps, untrusted tag) |
| Google search (voice/text intent) | PASS | `local_intents` google family tests |
| Read page text / extract info | PASS | `read_page` (URL fetch + tab ref), browser tests |
| YouTube search + play | PASS | `media.py` `play_youtube` tests (v7.2/v7.3) |
| Playback pause/resume, tab close/switch in Chrome | **PASS (tests; laptop pending)** | `media_control` (voice too), `close_browser_tab` R2, `switch_browser_tab` Ctrl+Tab; `test_v78_automation.py` 5/5 — v7.8 |
| Never touch passwords/cookies | PASS | no such code path exists; security scan clean |

## 5. Live information

| Feature | Status | Evidence |
|---|---|---|
| Live weather (temp/feels/humidity/wind/observed/source) | PASS | `weather.py` `test_v73` (fixture + no-invention) |
| Weather forecast / rain probability | PARTIAL | wttr.in current-conditions JSON only |
| Default location setting ("Khulna") | IMPLEMENTED IN SOURCE; HOST BUILD NOT VERIFIED | v7.9.1: Settings + Tauri preferences commands + runtime `AURA_HOME/preferences.json`; Python + UI + Rust tests added; Rust toolchain unavailable locally |
| Date/time | PASS | local intents / status |
| News search + web research + citations | PASS | `research/` citation-locked summarizer tests |
| No fictional live data | PASS | `test_get_weather_never_invents_a_number_on_failure` |

## 6. Screen intelligence & recording

| Feature | Status | Evidence |
|---|---|---|
| Screenshot capture + saved path | PASS | `test_v73/v74` (PNG signature, AURA_HOME only) |
| Screenshot shown in chat UI | PASS | `HomeChat.test.tsx` inline image (asset protocol) — v7.6 |
| Explain the screen (AI vision, R2 approval) | PASS | `test_v74` describe tests + provider sanitisation |
| OCR visible text | NOT IMPLEMENTED (degraded off) | BUG-008; vision verb covers understanding |
| Screen recording → real mp4 (2–120 s) | PASS | `test_v74` (`ftyp` container check) + Windows CI |
| GIF fallback + honest caps | PASS | `test_v73/v74` fallback tests |
| Recording indicator / early stop | **PASS (tests; laptop pending)** | ⏺️ indicator + ⏹️ stop button (host marker, works while runtime is busy); `test_v78_automation.py` early-stop mp4 proof — v7.8 |
| Consent + bounded capture (no surveillance) | PASS | R2 cards; policy matrix |

## 7. Planner, policy, security, release

| Feature | Status | Evidence |
|---|---|---|
| Multi-step planning + execution | PASS | `test_v7x` planner/executor suites; `smoke_e2e` |
| Approval cards (R2/R4) + replay/expiry protection | PASS | approval tests (token compare constant-time, expiry fail-closed — audit checks) |
| `run_shell` deny (R5) | PASS | `smoke_e2e` "cancelled with E_POLICY_DENY and no approval offered" |
| Untrusted input cannot author R2+ | PASS | policy tests; ToolInvoke untrusted path tests |
| Provider fallback Gemini→Grok + sanitised errors | PASS | `router.py` tests |
| API key in OS credential store, never in webview | PASS | `voice.rs` + `provider_credentials.rs` tests |
| Installer (MSI) build | PASS | CI run 50487495581 → AURA-Windows-MSI 80 312 039 B |
| Update signature verification | PARTIAL | `scripts/sign_update.py` + updater tests exist; signed-update chain NOT TESTED on laptop |
| Clean install/uninstall/rollback on real laptop | NOT TESTED | needs the user's Windows 11 machine (checklist below) |

## Acceptance checklist for the user's Windows 11 laptop
(final acceptance cannot be marked from CI alone — master prompt §20)

1. Install MSI → app starts → runtime badge healthy.
2. Bangla + English + mixed conversation, chat + voice.
3. **Voice-to-PC** (after P0): "tell me the wifi status" / "open Chrome" spoken → action + spoken result.
4. Wi-Fi toggle card, Settings pages, system status.
5. Chrome + Google search + YouTube play (verify playback state).
6. Weather at your location; screenshot; 1-minute mp4 recording; screen explanation card.
7. Memory: search, export, delete; restart → history persists.
8. Approval cards appear for R2/R4; nothing runs without an explicit "yes".
9. Uninstall cleanly.
| v7.9 failure-reason visibility (🔧 line) | PASS (tests; laptop pending) |
| v7.9 frozen bundle completeness (10-module selftest) | PASS (frozen selftest in CI) |
| v7.9 locale-tolerant netsh parsing | PASS (tests) |
| v7.9 local greeting/app intents (offline) | PASS (tests) |
| v7.9 system_doctor diagnostics verb | PASS (tests; laptop pending) |
| v7.9 recall_memory voice tool (set 18) | PASS (tests; laptop pending) |
| v7.9 ChatGPT-style conversation tabs | PASS (vitest; laptop pending) |


## v7.9.1 local repair status (2026-12-20)

| Area | Result | Evidence / limitation |
|---|---|---|
| Weather default location preference | IMPLEMENTED IN SOURCE | `preferences.rs`, Settings panel, `weather.py`, Python and Rust tests; Tauri/Rust build not run locally |
| Bengali/English command language hint | IMPLEMENTED IN SOURCE | shared `lib/language.ts` wired to Home Chat, Voice Panel and Command Center; Vitest tests added, not run locally |
| Reviewed voice transcript for approval-gated actions | IMPLEMENTED IN SOURCE | explicit send click marks exact visible transcript as user intent; separate R2+ ApprovalCard remains mandatory; Vitest test added, not run locally |
| Provider status partial failure | IMPLEMENTED IN SOURCE | `Promise.allSettled` in Settings; regression test added, not run locally |
| Chat/dashboard readability | SOURCE UPDATED | typography and desktop column sizing improved; browser rendering not tested locally |
| Python source compilation | PASS | `python -m compileall -q runtime scripts installer` |
| Static contract/security audit | PASS | `bash audit.sh`: 88 passed, 0 failed, 3 skipped |
| Python pytest (35 files, grouped runs) | 354 PASS, 9 SKIP, 0 FAIL | one Chromium binary + eight Windows/pywinauto prerequisites skipped; `smoke_e2e.py` 6/6 PASS |
| React typecheck/Vitest/Vite production build | NOT TESTED | npm registry unavailable (EAI_AGAIN); `npm ci` could not install dependencies |
| Rust/Tauri compile and Rust tests | NOT TESTED | `rustc` and `cargo` are not installed in this environment |
| Windows native features / installer / real voice | NOT TESTED HERE | requires Windows 11, WebView2, microphone, Windows APIs, and actual credentials |
