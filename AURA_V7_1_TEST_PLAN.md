# AURA v7.1 — Test Plan

**Phase 0 deliverable.** What exists, what gets added, and how each master-prompt
acceptance scenario (TEST 1–14 / A–L) will be proven — including what can only be proven
on a real Windows 11 machine.

## 1. Gates (run after every phase; same as the v7 baseline)

| Gate | Command | Baseline on main (2026-12-18) |
| --- | --- | --- |
| Python suite | `pytest tests -q --deselect tests/test_browser.py::test_real_playwright_reads_fills_and_submits_a_local_page` | 253 passed, 8 skipped, 1 deselected |
| Contract audit | `PATH=/tmp/aura-venv/bin:$PATH bash agent/audit.sh` | 11/11 |
| Frontend typecheck | `npm run typecheck` (in `apps/desktop`) | clean |
| Frontend tests | `npm run test` | 19 files, 111 passed |
| Build | `npm run build` | ok, `npm audit` = 0 |
| SBOM freshness | CI (`scripts/gen_sbom.py` diff) | green |
| Windows CI | `windows-p1` on PR + main | green (native MSVC, full Python incl. real UIA/OCR, named pipe) |
| MSI CI | `windows-installer` on main | green (silent install/uninstall + version-rollback e2e) |

Rules: a failing gate blocks the phase (no hiding failures — prompt §23.11). Windows-only
tests must be marked/skipped honestly on Linux and **must actually run** on
`windows-latest` before any "Windows tested" claim (§23.19), with the run id recorded in
`STATUS.md` / acceptance report.

## 2. Existing test inventory (do not regress)

| Suite | Files | Count | Covers |
| --- | --- | --- | --- |
| `tests/*.py` | 23 | 253 (+8 skip, 1 deselect) | policy (approvals, expiry, replay, burst), planner, runtime, executor, verifier, session, memory, storage, task, sandbox, ipc, perception(+P6), browser, windows verbs/half/pipe/uia-real, updater, wiring, health, gemini smoke |
| `apps/desktop` vitest | 19 | 111 | App shell, HomeChat (9), HomeDashboard, VoicePanel (+native), CompanionOverlay, CommandCenter, Memory, Settings, Character, Approval, ipc, theme, live-relay server, persona |
| `agent/audit.sh` | — | 11 checks | no shell-exec, no secrets, HMAC, constant-time, single decide, expiry, path allow-list, schema sync, 20 verbs, permission matrix |
| CI Windows | `windows-p1` | — | real pywinauto click changes a window; Windows OCR reads a generated PNG; frozen sidecar build; pipe round-trip |
| CI MSI | `windows-installer` | — | build → silent install → uninstall → version-rollback msiexec e2e → artifact upload |

## 3. New tests per phase (all must be written with the feature, not after)

| Phase | New tests |
| --- | --- |
| 1 | `tests/test_recovery.py` (retry classification, no re-run of completed steps), `tests/test_audit.py` (R2+ audit rows, no secrets in log), vitest for progress rendering from real events |
| 2 | `tests/test_windows_launch.py` (launch allow-listed app → pid+title → close; unknown key refused; URL preset resolution), `tests/test_windows_audio.py` (set/get/±/mute read-back), `tests/test_windows_settings.py` (`ms-settings:` sections; unsupported → `E_UNSUPPORTED`), `tests/test_windows_status.py` (battery/network/disk/cpu/ram read-only), window list/switch tests in `test_windows_verbs.py` |
| 3 | `tests/test_browser.py` additions: `open_website` presets, default-browser launch evidence, navigation failure path |
| 4 | `tests/test_voice_bridge.py` (transcript → UserCommand → gate, untrusted flag, tool-call forwarding policy), vitest for listening/speaking/processing/cancel states |
| 5 | `tests/test_perception_p6.py` additions: element list extraction, untrusted tagging of visual context |
| 6 | `tests/test_messaging_contacts.py` (search, ambiguity → question, never-guess), preview-before-send enforcement test, WhatsApp/Messenger unsupported-refusal tests |
| 7 | `tests/test_research.py` (fixture HTML: title/date/source extraction; stale-date refusal; search-failure message; no fabricated citations) |
| 8 | memory export/retention tests in `tests/test_memory.py`; skills-parity vitest |
| 9 | emergency-stop test (stops between steps), cancellation sweep test, `agent/audit.sh` new checks |
| 10 | acceptance suite (below) re-run end-to-end |

## 4. Acceptance traceability (master prompt TEST 1–14 ≡ A–L)

"Automated" = pytest/vitest proves it in CI. "Windows" = must run on `windows-latest`
(or a real desktop) with a cited run id. "Desktop" = needs a real Windows 11 desktop
session (packaged app) — currently NOT_VERIFIED until performed.

| # | Scenario | Automated proof (added/extended) | Windows proof | Desktop proof |
| --- | --- | --- | --- | --- |
| 1 / A | "Chrome open করো" → Chrome launches, verified | `test_windows_launch.py`: launch + pid/title evidence; verifier returns ok | same test on `windows-latest` | packaged app manual run |
| 2 / B | "YouTube open করো" → browser + YouTube loads | preset resolution + `open_website` local-page test | URL launch test on CI | desktop run |
| 3 / C | "Volume 30% করো" → real volume = 30, verified | `test_windows_audio.py` set→get read-back | audio test needs an audio device on runner (else honest skip + desktop run) | desktop run |
| 4 / D | "Volume বাড়াও" → increases, bounded | `test_windows_audio.py` ± bounds | same | desktop run |
| 5 | "Settings open করো" → Settings launches | `test_windows_settings.py` URI launch evidence | CI | desktop run |
| 6 | "Bluetooth settings" → correct destination | settings section → `ms-settings:bluetooth` resolution test | CI | desktop run |
| 7 / E | "Facebook open করো" → selected browser opens Facebook | preset test (no headless fake) | CI | desktop run |
| 8 / F,G | WhatsApp/Messenger message: recipient+body confirmed before send | contacts + preview-before-send tests; `send_message` remains R4 CONFIRM (existing policy tests) | CI | desktop run **only if a channel is officially wired**; otherwise documented limitation, acceptance stays NOT_VERIFIED |
| 9 / H | Today's news → live search + dated source links | `test_research.py` fixtures (dates, sources, failure path) | — (network) | desktop run with configured search key; no key → honest "unavailable" |
| 10 / I | "What's on my screen" → capture analyzed with permission | `test_perception*` capture/consent/OCR (exists) + new element-list test | real OCR/UIA tests already green on CI | desktop run |
| 11 / J | Multi-step → sequential, progress, verified outcomes | `test_runtime.py` multi-step + new progress-event test | CI | desktop run |
| 12 / K | Cancel → stops safely | cancel-from-every-state tests (`test_task.py` exists) + mid-execution cancel test | CI | desktop run |
| 13 / L | Provider down → fallback/failure, no re-run of completed steps | `test_recovery.py` + existing fixture/fallback tests | — | desktop run |
| 14 | Missing tool → honest limitation | planner unknown-verb test (exists) + new backend-missing refusal tests | CI | desktop run |

Bangla **and** English command variants for every planner-facing test (fixtures include
mixed-language goals; add explicit bn/en pairs for new intents).

## 5. Honesty rules (written into the acceptance report)

1. A feature is listed as shipped only if: implemented ∧ connected ∧ tested ∧
   (Windows-tested if Windows-specific) ∧ limitations stated.
2. Skipped-on-Linux tests count as **not tested** until the Windows run is green.
3. `open_app`-class verbs are not "verified" until the verifier observes pid+title —
   an "uncertain" verifier result is reported as uncertain, never as success.
4. No acceptance row is marked passed from a mock-transport UI run alone.
5. Every claim cites evidence: test name, CI run id, or screenshot path.
