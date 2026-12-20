> **নথির অবস্থা (2026-12-19):** এই v7.1 পরিকল্পনাটি ঐতিহাসিক audit snapshot; এটি বর্তমান feature inventory নয়। পরবর্তী v7.1.1–v7.4 কাজ `STATUS.md`-এ নথিভুক্ত। বর্তমান সক্ষমতা যাচাইয়ের সময় এই নথির পুরোনো MISSING/NOT_CONNECTED টেবিলকে বর্তমান সত্য হিসেবে ব্যবহার করবেন না।

# AURA v7.1 — Implementation Plan

**Phase 0 deliverable.** Produced from a source audit of this repository on 2026-12-18
(branch `arena/a7d17738-aura-v7-agent`, base `ad899f1` = main after PR #28).
Nothing in this plan is marked COMPLETE without source evidence; where the code exists but
the wiring does not, the status is NOT_CONNECTED / BACKEND_MISSING.

---

## 1. How this audit was performed

Read before deciding (per master prompt §3 and §26):

| Area | Sources read |
| --- | --- |
| Architecture docs | `STATUS.md`, `RELEASE.md`, `README.md`, `docs/adr/ADR-001..024`, `docs/threat-model.md`, `contracts/permission_matrix.md` |
| Contracts | `contracts/tools.schema.json` (20 verbs), `contracts/ipc.schema.json`, `agent/gen_contracts.py` (generator + risk→policy table) |
| Python runtime | `runtime/myagent/**` (40 modules): `runtime.py`, `task.py`, `wiring.py`, `policy/policy.py`, `providers/router.py`, `orchestration/{input_router,planner,session,verifier,persona}.py`, `tools/{executor,apps,browser,messaging,system,windows_input,windows_uia}.py`, `perception/{capture,ocr,events,untrusted}.py`, `memory/manager.py`, `storage/db.py`, `security/sandbox.py`, `api/{server,ipc,devserver}.py`, `diagnostics/health.py` |
| Rust host | `apps/desktop/src-tauri/src/{lib,bridge,sidecar,transport,voice,ptt,provider_credentials}.rs` |
| Frontend | `apps/desktop/src/lib/{ipc,mock,runtime,live-relay.server}.ts`, `App.tsx`, features: dashboard, voice, command-center, settings, memory, skills, character, approval |
| Tests | `tests/*.py` (23 files, 253 passed / 8 skipped / 1 deselected in this sandbox), `apps/desktop` vitest (19 files, 111 passed), `agent/audit.sh` (11/11) |
| CI | `.github/workflows/windows-p1.yml`, `.github/workflows/windows-installer.yml` (both green on main, incl. real UIA click + Windows OCR on `windows-latest`) |

## 2. Architecture as built (the real pipeline)

```
UI (React)  ──UserCommand/ConfirmResult/CancelTask/IntakeFrame/MemoryManage──►  api/ipc bridge
                                                                                  │
voice: Gemini Live relay (voice-only, no tools) ──transcript + explicit bridge──►  │
voice: VoicePanel "bridge" button ──same UserCommand op (untrusted_source)──────►  │
                                                                                  ▼
                        input_router.Router.admit  (size limits, PII redaction, images)
                                                                                  ▼
                        Runtime.handle_command  →  Task state machine
                          RECEIVED→INTERPRETING→PLANNING→POLICY_CHECK→
                          [AWAITING_APPROVAL]→EXECUTING→VERIFYING→COMPLETED/FAILED/CANCELLED
                                                                                  │
        providers.Router (Gemini primary → Grok fallback → fixture replay)         │
                        Planner: goal → ≤8 typed steps (JSON, schema-checked)      │
                                                                                  ▼
                        PolicyEngine.decide  (single gate, R0..R5, HMAC approvals)
                                                                                  ▼
                        Executor.execute  (contract-synced TOOLS table, evidence out)
                          backends: UIA(pywinauto) · input(pygetwindow/pywinauto)
                                   capture(mss+broker token) · browser(Playwright)
                                   messaging(Outbox: mail/telegram/sms wired; whatsapp none)
                                   system(SystemControl — NO backend injected)
                                                                                  ▼
                        Verifier (evidence shapes; open_app → "uncertain" by design)
                                                                                  ▼
                        ActionResult events → UI (plan cards, approval cards, evidence)
```

Security spine (already enforced, do not regress): ADR-001 model never executes ·
ADR-002 single policy gate · ADR-006 approval bound to payload · ADR-007 API before
automation · ADR-011 injected Windows verbs (fail loudly, never fake) ·
ADR-016 evidence before completion · ADR-017 bounded session context ·
`run_shell` = R5 DENY in the contract (absent by design).

## 3. Capability classification (master prompt §3)

Legend: **C** COMPLETE · **P** PARTIAL · **M** MISSING · **BC** BACKEND_MISSING ·
**NC** NOT_CONNECTED · **NV** NOT_VERIFIED · **UI** UI_ONLY

### 3.1 Orchestration & security (prompt §4, §10, §13, §17)

| Capability | Status | Evidence |
| --- | --- | --- |
| Agent orchestrator (task → plan → gate → execute → verify) | C | `runtime.py` pipeline; `tests/test_runtime.py` (20) |
| Intent understanding via provider (not phrase matching) | C | `planner.py` + `providers/router.py`; planner never hardcodes phrases; `tests/test_planner.py` (22) |
| Task planner, ≤8 typed steps, unknown verbs dropped | C | `planner.py` `MAX_STEPS`, `E_STEP_BUDGET` |
| Tool registry = contract, no sneaking functions in | C | `executor.py` TOOLS checked against contract at import; `audit_registry`; audit.sh "20 verbs" |
| Permission manager / risk classes R0–R5, HMAC approvals | C | `policy/policy.py` (322 lines), `tests/test_policy.py`, audit.sh HMAC + constant-time checks |
| Execution state manager (full state machine, cancel from every state) | C | `task.py` transitions incl. cancel/ pause / re-run one step |
| Result verifier (evidence shapes; never claim unverified) | C | `verifier.py`, ADR-016, `tests/test_verifier.py` (7) |
| Conversation manager / bounded context | C | `session.py`, ADR-017 |
| Long-term memory with consent, provenance, CRUD-only injection | C | `memory/manager.py`, ADR-018/019, `tests/test_memory.py` |
| Provider fallback preserving context | C | `Router([Gemini, Grok])` + fixture; `test_gemini_smoke.py` |
| API keys in OS credential store (never plaintext) | C | Rust `keyring::Entry` (`provider_credentials.rs`), ADR-024 |
| Error recovery manager (retry policy, structured errors) | P | `providers` retryable flags + `errors.py` codes; no dedicated recovery module / resume-after-failure policy |
| Emergency stop | P | `CancelTask` per task exists; no global kill-switch / pause-all |
| Audit log | P | `store.trace(...)` per task exists; `diagnostics/audit.py` + `telemetry.py` unbuilt (noted in STATUS.md) |

### 3.2 Windows PC control (prompt §5 — highest priority)

| Capability | Status | Evidence |
| --- | --- | --- |
| `open_app` allow-list resolution | C | `apps.py` (7 keys), unknown key refused `E_SCOPE_DENIED` |
| **Actual application launch** | **NC** | `_open_app` returns `pid: None, window_title: None` with note "launch is host-side (Tauri)"; **no Rust launcher exists** (`src-tauri` grep: only sidecar spawn); verifier returns "uncertain — host launch has not been observed" |
| App discovery / aliases / URLs / args | M | fixed 7-entry allow-list only; no discovery, no `edge`/`firefox`/`settings`/`taskmgr`, no URL open |
| `set_volume` verb + schema | C | contract R1, `system.py` validates 0..100 |
| **Real volume backend** | **BC** | `SystemControl.backend` is never injected in `wiring.build_executor` → production always raises `ToolFailed("no audio backend installed")`; `pycaw` not in `requirements.lock` (STATUS.md: "a real audio device for pycaw" still open) |
| get / ± / mute volume verbs | M | contract has only `set_volume` |
| Window focus / close / move | C | `windows_input.py` + `test_windows_verbs.py` (33) on `windows-latest` |
| Window list / active title / switch | M | no verb |
| Keyboard / mouse (type_keys, click_at, scroll) | C | `windows_input.py`, CI-tested |
| UIA click_element / set_value by element name | C | `windows_uia.py` ADR-004; **real** click test `test_windows_uia_real.py` green on CI; password fields refused |
| Settings navigation (ms-settings: URIs) | M | no module, no verb |
| Wi-Fi / Bluetooth on-off, battery, network, disk, CPU, RAM | M | no module, no verb |
| Brightness / power | M | no module |

### 3.3 Browser (prompt §5.2)

| Capability | Status | Evidence |
| --- | --- | --- |
| Read page / fill form / submit (headless Playwright) | C | `browser.py` worker-thread backend, host guard, `tests/test_browser.py` (20); e2e against a **local** page in CI |
| Open a real site in the user's browser (Chrome/YouTube/Facebook…) | M | no verb; `read_page` fetches in headless, does not open the user's browser |
| Click links / read titles / visible elements in live browser | P | `click_element` works against **window** UIA, not browser DOM; no DOM click verb |
| Persistent user sessions | NV | not implemented (deliberate; needs explicit secure config) |

### 3.4 Screen intelligence (prompt §6)

| Capability | Status | Evidence |
| --- | --- | --- |
| Window capture with consent token (broker) | C | `perception/capture.py`; token minted by runtime, caller cannot smuggle; `test_perception.py` |
| OCR (Windows.Media.Ocr) + PII/injection tagging | C | `perception/ocr.py`, `untrusted.py`, `events.py`; **real** OCR test green on CI (`test_windows_half.py`) |
| UIA tree inspection (accessibility tree) | C | `windows_uia.py` + element snapshots as evidence |
| Screen context into a command (`use_screen_context`) | C | `IntakeFrame` op + `ContextExtractor`; P6 HUD intake tests (29) |
| Visual reasoning over screenshots by the model | P | images can ride `IntakeFrame`; no dedicated visual-reasoning module (`perception/visual_reasoning.py` absent) |
| Coordinate-only blind clicking | — | **forbidden by contract** (ADR-004) — keep it that way |

### 3.5 Messaging (prompt §7)

| Capability | Status | Evidence |
| --- | --- | --- |
| Draft → confirm → send pipeline with approval | C | `draft_message` R1 + `send_message` R4 CONFIRM, HMAC-bound approval; Outbox persistence |
| Channels: mail, telegram (bot API), sms | C (wired) | `messaging.py CHANNELS`; telegram `wired: bot_api` |
| **WhatsApp** | **NC** (policy) | `wired: "none"` — Cloud API needs a business account; browser automation explicitly not wired |
| **Messenger / Facebook** | M | not in `CHANNELS` at all |
| Contact search / resolution / ambiguity confirmation | M | target is a raw string; no contact module |
| Delivery verification | P | API channels return provider `message_id`; no UI-state verification (and none possible until a channel is wired) |

### 3.6 Live web research (prompt §8)

| Capability | Status | Evidence |
| --- | --- | --- |
| Search provider, news retrieval, source/date extraction, summarizer | **M** | no `runtime/myagent/research/` package, no search verb, no provider integration anywhere |

### 3.7 Voice (prompt §9)

| Capability | Status | Evidence |
| --- | --- | --- |
| Live voice session (Gemini Live WS relay) | C (voice-only) | `live-relay.server.ts`, ADR-022; PTT in Rust `ptt.rs` |
| Transcript → same orchestrator as text | P | VoicePanel "bridge" sends `UserCommand` with explicit send (same gate, untrusted) — **manual bridge, not automatic** |
| **Tool calling inside the live session** | **NC** | relay explicitly disables `toolCall` ("voice-only mode"); prompt requires the session to invoke tools |
| STT/TTS provider modules (`voice/stt.py`) | M | unbuilt (STATUS.md §next-3) |
| Wake word | M | not implemented (prompt allows it to be configurable/later) |
| Voice permission / mic states / error recovery | P | UI states exist; permission handling not implemented natively |

### 3.8 Build, installer, UI (prompt §15, §19)

| Capability | Status | Evidence |
| --- | --- | --- |
| Tauri 2 + Rust host + Python sidecar, named pipe ACL | C | `sidecar.rs`, `transport.rs`; CI native MSVC + pipe round-trip green |
| MSI build, silent install/uninstall + version-rollback e2e in CI | C | `windows-installer.yml` green on main (artifact `AURA-Windows-MSI`, 35,159,334 B, 2026-12-18) |
| Signed updates (Ed25519), rollback | C | `installer/updater.py`, `scripts/sign_update.py`, `test_updater.py` (29) |
| Packaged sidecar path inside an installed app | NV | not yet run on a real Windows desktop (STATUS.md, honest limit) |
| Tauri window launch on a real desktop | NV | same |
| UI: avatar, chat, plan/approval cards, memory, skills, settings, status, safe mode, voice rail, notes | C | vitest 111; Playwright screenshots in `review_assets/` |
| UI: live transcript + tool-execution progress from real events | P | plan/approval/result events exist; per-step *running* progress events not streamed |
| UI: Agents area | M | no Agents panel in nav |

## 4. Gap → phase mapping (master prompt §22)

| Prompt phase | State after audit | v7.1 work to do |
| --- | --- | --- |
| 0 Source audit | **done (this document)** | keep docs current |
| 1 Agent orchestration | ~85% exists | error-recovery module, global emergency stop, per-step running progress events, audit/telemetry module, conversation export |
| 2 Windows PC control | ~40% | **launch backend (Rust host)** + app discovery/aliases/URLs; **audio backend (pycaw/winsdk)** + get/±/mute verbs; `ms-settings:` navigation; battery/network/disk/CPU/RAM status verbs; window list/switch |
| 3 Browser automation | ~35% | `open_website` verb (user's default/requested browser), site presets (YouTube/Facebook/…), DOM read title/visible text beyond current read_page |
| 4 Voice-to-action | ~45% | wire live-session tool calls to the same orchestrator (or explicit auto-bridge with confirmation UX), `voice/stt.py` + configurable TTS, interruption/cancel |
| 5 Screen intelligence | ~75% | visual reasoning pass (feed capture to model), element-identification loop for "which button" answers |
| 6 Messaging | ~35% | contact module + resolution/ambiguity; WhatsApp via official Cloud API config (or documented refusal); Messenger limitation doc — **do not claim integration until real acceptance passes** |
| 7 Live web research | 0% | `research/` package: search provider (configurable key), fetch/parse, date validation, source links, Bangla/English summarizer; new verbs `search_web` / `get_latest_news` |
| 8 Memory & skills | ~80% | skills registry ↔ tool discovery parity (UI already honest about gap), memory export/retention controls |
| 9 Security & stability | ~80% | global stop, audit log module, threat-model refresh for new verbs, cancellation sweep |
| 10 Release | ~70% | re-run acceptance on Windows 11 desktop, packaged-sidecar verification, docs (SECURITY.md, USER_GUIDE_BN.md, ACCEPTANCE_REPORT) |

## 5. Engineering decisions (recorded per master prompt §23)

1. **No rewrite.** Every gap above is filled inside the existing composition root
   (`wiring.py`), contract generator (`agent/gen_contracts.py` + `review_assets/AURA_v7_model.json`),
   executor table, and IPC contract — never by bypassing them.
2. **Contract-first verbs.** A new capability = model JSON entry → `gen_contracts.py` →
   `contracts/*` → `TOOLS` handler → backend → tests. Risk class comes only from the
   `R0..R5` table in the generator (no per-verb policy exceptions).
3. **Backends fail loudly.** Missing Windows backend ⇒ `E_TOOL_FAILED` with the missing
   dependency named — never a simulated success (ADR-011).
4. **WhatsApp/Messenger honesty.** No browser-automation messaging will be shipped as
   "integration"; official APIs only, otherwise a documented limitation (prompt §7).
5. **Voice tools reuse the text pipeline.** Whatever gains tool access (live session or
   auto-bridge) goes through `input_router` → `Runtime.handle_command` → policy gate —
   voice never bypasses permissions (prompt §9).
6. **Verification environment.** This sandbox is Linux: Windows-only tests run on
   GitHub Actions `windows-latest` (already green). Any Windows acceptance claim in v7.1
   must cite a run id (prompt §23.19).

## 6. Definition of done (per feature, required in the final report)

For every feature the acceptance report must answer: Implemented? · Connected? · Tested? ·
Tested on Windows? · Verified in packaged app? · Known limitations?
Anything not demonstrated on Windows 11 stays PARTIAL / NOT_VERIFIED (prompt §25).

## 7. Acceptance criteria traceability

Master-prompt acceptance A–L → owning phase → evidence type: see `AURA_V7_1_TEST_PLAN.md`
§4 for the full traceability table (each row names the automated test or the Windows run
that will prove it).
