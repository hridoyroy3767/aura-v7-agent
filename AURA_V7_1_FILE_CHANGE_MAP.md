# AURA v7.1 — File Change Map

**Phase 0 deliverable.** Which files each v7.1 capability touches, and the rules for
touching them. Companion to `AURA_V7_1_IMPLEMENTATION_PLAN.md`.

## 0. Non-negotiable change protocol

**Adding a tool verb (any phase):**

1. `review_assets/AURA_v7_model.json` — add the verb with its risk class (source of truth).
2. `python3 agent/gen_contracts.py` — regenerates `contracts/tools.schema.json`
   (never hand-edit generated contracts; CI checks drift via `agent/audit.sh`).
3. `runtime/myagent/tools/executor.py` — add `_handler` + `TOOLS` entry
   (import-time check vs contract fails the suite if either side drifts).
4. Backend module (below) — real implementation or an explicit fail-loud stub.
5. `runtime/myagent/policy/policy.py` — only if a new risk rule is needed (avoid; prefer
   the R0..R5 table already in `agent/gen_contracts.py`).
6. `apps/desktop/src/lib/mock.ts` — risk-class map entry (mock transport parity).
7. Tests: handler unit test + policy test + planner/registry test (see TEST_PLAN).

**Changing IPC (either side):** `contracts/ipc.schema.json` + `agent/gen_contracts.py`
(if generated) + `runtime/myagent/api/ipc.py` + `apps/desktop/src/lib/ipc.ts` in the SAME
commit — both sides validated (rule 14 of master prompt).

**Never:** add a handler without a contract verb; bypass `PolicyEngine.decide`; put API
keys in frontend code; hardcode user-specific paths outside the documented allow-list
format; delete a working module without an ADR note in `docs/adr/`.

---

## Phase 1 — Agent orchestration close-out

| File | Change |
| --- | --- |
| `runtime/myagent/orchestration/recovery.py` | **NEW** — error-recovery manager: classify `AuraError` codes, decide retry / re-plan / fail, never re-run completed steps |
| `runtime/myagent/runtime.py` | wire recovery into `_execute`; emit per-step `running` progress in the task trace |
| `runtime/myagent/diagnostics/audit.py` | **NEW** — append-only audit log for R2+ actions (verb, args digest, verdict, task id, ts) |
| `runtime/myagent/diagnostics/telemetry.py` | **NEW** — token/latency counters per provider (no content) |
| `runtime/myagent/task.py` | global pause/stop flag (emergency stop) checked between steps |
| `runtime/myagent/api/ipc.py` + `contracts/ipc.schema.json` | optional `TaskProgress` event (if not covered by existing `ActionResult`) |
| `apps/desktop/src/lib/ipc.ts` + dashboard UI | render running-step progress from real events (no fake indicators) |
| `tests/test_recovery.py`, `tests/test_audit.py` | **NEW** |

## Phase 2 — Windows PC control (highest priority)

### 2a. Application launch (closes the NOT_CONNECTED gap)

| File | Change |
| --- | --- |
| `apps/desktop/src-tauri/src/launch.rs` | **NEW** — host-side launcher: allow-listed path only, `ShellExecute`/`std::process`, returns `pid` + first window title; discovery helper (App Paths, Start Menu `.lnk` scan) behind the same allow-list policy |
| `apps/desktop/src-tauri/src/bridge.rs` | expose launch op to the runtime/UI path used by `open_app` |
| `runtime/myagent/tools/apps.py` | extend allow-list keys (edge, firefox, settings, taskmgr, code, …); add URL presets (youtube, facebook, gmail, whatsapp-web, google) as `site:` keys; keep "key never command line" |
| `runtime/myagent/tools/executor.py` | `_open_app` returns launch evidence from the host (pid, window title) instead of `pid: None` |
| `runtime/myagent/orchestration/verifier.py` | `open_app` verification: pid alive + window title observed → `ok` (replaces unconditional "uncertain") |
| `runtime/myagent/tools/apps.py` tests + `tests/test_windows_launch.py` | **NEW** — CI: launch notepad, assert pid + title, close it |

### 2b. Real audio

| File | Change |
| --- | --- |
| `requirements.lock` | add `pycaw` (+ `comtypes`) under `sys_platform == "win32"`; regenerate `SBOM.json` (`scripts/gen_sbom.py`) |
| `runtime/myagent/tools/system.py` | `get_volume`, `increase_volume`, `decrease_volume`, `mute`, `unmute` beside `set_volume`; verification = read-back from OS |
| `runtime/myagent/wiring.py` | inject the real audio backend into `Executor.system` on Windows (today: never injected) |
| `agent/gen_contracts.py` + model JSON | new R1 verbs (get is R0) |
| `tests/test_windows_audio.py` | **NEW** — CI: set 30 → get 30; ± stays in 0..100; mute round-trip |

### 2c. Settings, devices, window inventory

| File | Change |
| --- | --- |
| `runtime/myagent/tools/system.py` (or `runtime/myagent/tools/settings.py` **NEW** if it outgrows one file) | `open_windows_settings(section)` via documented `ms-settings:` URIs; `get_system_status` (battery, network, disk, cpu, ram — read-only, R0/R1) |
| `runtime/myagent/tools/network.py` **NEW** | `set_wifi_state` / `set_bluetooth_state` — only where Windows allows without UAC; otherwise refuse with `E_UNSUPPORTED` (never fake) |
| `runtime/myagent/tools/windows_input.py` | `list_windows`, `get_active_window`, `switch_window` |
| model JSON + `gen_contracts.py` + `executor.TOOLS` + `mock.ts` | per protocol §0 |
| `tests/test_windows_status.py`, `tests/test_windows_settings.py` | **NEW** — CI |

## Phase 3 — Browser automation

| File | Change |
| --- | --- |
| `runtime/myagent/tools/browser.py` | `open_website(url|preset)` — launches the user's browser (via host launcher), separate from headless `read_page`; `page_meta(url)` → title/visible text for verification |
| `apps/desktop/src-tauri/src/launch.rs` | URL launch support (default browser / requested) |
| model JSON + contract + `TOOLS` + `mock.ts` | new R1 verb `open_website` |
| `tests/test_browser.py` | extend: preset resolution, navigation-failure error path, local-page e2e already present |

## Phase 4 — Voice-to-action

| File | Change |
| --- | --- |
| `apps/desktop/src/lib/live-relay.server.ts` | remove voice-only hard block in a controlled way: forward `toolCall` events as `UserCommand`-equivalent requests **through the existing bridge** with the same confirmation UX (or keep explicit-send and document; decision recorded in ADR) |
| `apps/desktop/src/features/voice/use-live-voice.ts` | state machine: listening/speaking/processing + cancel |
| `runtime/myagent/voice/stt.py` **NEW** | configurable STT provider interface (used when relay transcription is off) |
| TTS | provider interface + natural Bangla voice config (config var, no key in UI) |
| `docs/adr/ADR-025-voice-tool-calling.md` | **NEW** — how voice reaches the gate without bypassing it |
| `tests/test_voice_bridge.py`, `use-live-voice` vitest | **NEW** |

## Phase 5 — Screen intelligence

| File | Change |
| --- | --- |
| `runtime/myagent/perception/visual_reasoning.py` | **NEW** — build a screen-context message (capture + OCR + element names) for the planner; images tagged `untrusted` |
| `runtime/myagent/perception/screen_context.py` | **NEW** (if split) — "what is on screen" answer path |
| `runtime/myagent/runtime.py` | `use_screen_context` already admitted; extend extraction to element list |
| `tests/test_perception_p6.py` | extend with element-identification cases |

## Phase 6 — Messaging

| File | Change |
| --- | --- |
| `runtime/myagent/messaging/contacts.py` | **NEW** — contact store (user-owned), search, ambiguity → planner question (never guess) |
| `runtime/myagent/tools/messaging.py` | wire `search_contact(name, platform)`; WhatsApp stays official-Cloud-API-only (`wired` map updated only when a token is configured); Messenger: explicit `E_UNSUPPORTED` + doc until an official path exists |
| `runtime/myagent/messaging/message_confirmation.py` | **NEW** — preview payload (recipient + exact body) enforced before R4 send |
| `runtime/myagent/messaging/delivery_verification.py` | **NEW** — provider message_id → verified receipt; browser channels = documented NOT_VERIFIED |
| model JSON + contract + `TOOLS` | new R1 `search_contact`, R4 stays `send_message` |
| `tests/test_messaging_contacts.py` | **NEW** |

## Phase 7 — Live web research

| File | Change |
| --- | --- |
| `runtime/myagent/research/search.py` | **NEW** — configurable search provider (key from OS credential store; provider interface so it is swappable) |
| `runtime/myagent/research/web_fetch.py`, `page_parser.py` | **NEW** — fetch, title/date/source extraction, dead-page handling |
| `runtime/myagent/research/news_research.py`, `summarizer.py` | **NEW** — recency filter, Bangla/English summary with source links; refuse to invent dates/citations |
| `runtime/myagent/tools/executor.py` + model JSON | verbs `search_web(query)` R0/R1, `get_latest_news(topic)` R1 — outputs tagged `untrusted` into planner context |
| `requirements.lock` + `SBOM.json` | only if a search SDK is required (prefer stdlib/HTTP) |
| `tests/test_research.py` | **NEW** — fixture-based: parsing, date validation, failure path ("live info unavailable") |

## Phase 8 — Memory & skills

| File | Change |
| --- | --- |
| `runtime/myagent/memory/manager.py` | export + retention controls (delete/expire) |
| `apps/desktop/src/features/skills/*` | skills registry shows real verbs from the contract (discoverable tools, honest parity) |

## Phase 9 — Security & stability

| File | Change |
| --- | --- |
| `runtime/myagent/policy/policy.py` | review new verbs' risk classes; burst guard for new destructive ops |
| `docs/threat-model.md` | refresh for research/messaging/voice additions |
| `runtime/myagent/task.py` + UI | emergency stop (stop-all) + per-step cancellation sweep |
| `agent/audit.sh` | add checks: no new verb without tests; no raw `run_shell`-like path |

## Phase 10 — Release & docs

| File | Change |
| --- | --- |
| `STATUS.md` | per-phase update with verified facts + run ids |
| `SECURITY.md`, `USER_GUIDE_BN.md`, `AURA_V7_1_ACCEPTANCE_REPORT.md` | **NEW** |
| `README.md`, `ARCHITECTURE.md` (if present) / `docs/` | align with v7.1 |
| `.github/workflows/windows-installer.yml` | unchanged unless packaging changes (SBOM gate applies) |
| `RELEASE.md` | checklist re-run for v7.1 tag |

## Files that must NOT change without an ADR

- `contracts/tools.schema.json` by hand (generated).
- `runtime/myagent/policy/policy.py` decision flow (single gate — ADR-002).
- Approval binding semantics (ADR-006) and evidence requirements (ADR-016).
- `run_shell` staying R5/DENY.
