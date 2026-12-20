# AURA — build status

Last updated: 2026-12-18 · every number below is reproducible with the commands shown.

## দ্রুত অগ্রগতি (বাংলা)

- **যা কাজ করছে:** নিরাপদ approval/policy core, Python runtime, Memory Explorer, ৩টি fixed persona profile ও consent-gated screen context। Active PR #25-এ responsive AURA workspace ও native keyring Settings-এর সঙ্গে opt-in always-on-top animated companion এবং allowlisted global push-to-talk যুক্ত করার কাজ চলছে। PTT শুধু আগে থেকে explicit-consented Live session-এ মাইক খোলে; session শুরু বা background capture করে না। Daily web brief ও phone remote এখনো অসম্পন্ন। Voice transcript থেকে task পাঠাতে আলাদা explicit action এবং একই policy/approval gate থাকে।
- **যাচাই:** বর্তমান commit `0f5fe15`-এ `npm run verify` — typecheck, **93/93 tests**, production build PASS; `npm audit` **0 vulnerabilities**; `agent/audit.sh` **11/11 PASS**। Windows run **50100214391** PASS: full Python/named-pipe/Playwright, frontend, Rust formatting, frozen runtime, MSVC Tauri compile ও native Rust tests। Tauri installed-app UI/overlay interaction, real keyring/provider calls, এবং MSI install proof এখনও NOT TESTED।
- **P2 provider কাজ:** Gemini/Grok request handling, secret-safe errors, bounded responses, transient error-এ একবার bounded retry ও provider fallback; Grok এখন xAI Responses API (`grok-4.7`) ও planner JSON Schema mode ব্যবহার করে। Gemini adapter-এ saved OS credential store থেকে runtime subprocess-এর env-এ key bridge যুক্ত; text model allowlist + `AURA_GEMINI_MODEL` option যোগ (default `gemini-3.8-flash`, Gemini 4 Hydrogen/3.8/3.6/3.5 Flash-Lite/3.1 Flash-Lite ও Gemma 4 IDs)। Offline planner tests 27/27 pass, including every allowlisted model ID, selected-model URL routing, and outage/error sanitization; health tests pass. Full Python suite: 217 collected, 216 passed and 1 Windows-only skip. Added `docs/GEMINI_MODELS_BN.md` with model choices, configuration and free-tier/data-use caveats. Tauri host compile here blocked because Linux environment lacks `gdk-3.0`; Windows CI/build still needed. Updated `.github/workflows/windows-p1.yml` to trigger on Gemini provider/planner changes and run full Python suite (including Windows named-pipe, P2 mocked planner), Rust host compile/tests, and frontend checks; workflow was pushed and run on GitHub; first run failed during collection due Linux-only `/tmp` and was fixed with `tempfile.gettempdir()`. Next run failed at SBOM freshness: generator stored OS-native path separators, so Windows produced backslashes while committed SBOM used Linux forward slashes. Fixed generator with canonical POSIX paths, added regression assertion, regenerated SBOM, and expanded workflow path filters. After the SBOM fix, the next GitHub Windows run exposed test portability issues: `tests/test_policy.py` hard-coded `/home/user/Documents`, and two runtime assertions decoded Bengali files with Windows' locale encoding. Changed policy test root to `tempfile.gettempdir()` and explicit UTF-8 reads; targeted runtime+policy tests 22/22 pass and full local suite now 217 passed + 1 Windows-only skip (218 collected). Latest GitHub run exposed one more Windows issue: configured allow-root path is not normalized before comparison (Windows 8.3 path alias). `path_allowed()` now resolves roots as well as targets and has an alias regression test; targeted policy/runtime/SBOM tests pass. Updated CI trigger path. The final Windows rerun after the Playwright dependency, Chromium install step, and JSON-escaped fixture-root fix passed end-to-end (run 49743207915, 2026-12-16). **Live-smoke harness ready (2026-12-16):** `scripts/gemini_smoke.py` runs one bounded real planning call through `build_messages` → `GeminiProvider` → `Planner` → policy, prints only a fixed ASCII summary (never the key), and exits 2 with setup help when `GEMINI_API_KEY` is absent — no request attempted. Manual-only workflow `.github/workflows/gemini-smoke.yml` (`workflow_dispatch`, never push/PR) plus 4 offline tests (PR #3, CI green: 49769992021 / 49770919426). The first live call still needs the user to add the repository secret `GEMINI_API_KEY` and press Run workflow. **Real provider behavior remains NOT TESTED** until that run; no provider call or key access by assistant.
- **P3 voice error-path instrumentation:** roadmap-এর "response parser/error path isolate" ধাপ এখন code+test-এ আছে — প্রতিটি voice failure-এ machine-readable `reason` (`response-decode`, `response-process`, `server-rejected`, `relay`, `socket`, `startup`, `timeout`, `setup`), decode failure-এ frame shape+size ও classified cause (কোনো payload/audio ছাড়া), `JSON.parse`-এর snippet-echoing message বাদ। +৯ নতুন UI test (মোট 63/63) — PR #4, CI green (49773819312 / 49774555874)। তারপর নতুন MSI build সফল (49774555714, artifact `AURA-Windows-MSI`)। ব্যবহারকারীর installed app-এ পরবর্তী voice failure এখন ঠিক কোন category-তে হয়েছে সেটা দেখাবে; root cause সেই নতুন message থেকে নির্ধারিত হবে। **P3 gate-এর “read and correct” অংশ বন্ধ (PR #6):** প্রতিটি transcript লাইনে সংশোধন → textarea → সংরক্ষণ/বাতিল (খালি draft save হয় না), status chip-এ mute অবস্থায় “মাইক বন্ধ”; +৩ integration test (মোট 66/66) — CI green (49784546887 / 49785951311), নতুন MSI সফল (49785951247)। User live conversation চালিয়েছেন (নিজের রিপোর্ট)।
- **PR #8 (2026-12-16) — P1 lifecycle proof + P4 export + Windows-half:** `sidecar.rs`-এ প্রথম lifecycle tests (cfg(test) spawn hook): live child restart হয় না; kill → backoff-সহ restart → MAX_RESTARTS=3-এ sticky SafeMode; failed respawn-এ `Restarting(n)`; প্রথম backoff ঘড়িতে মাপা। নতুন `sidecar/job.rs`: kill-on-close Windows Job Object (kernel32 FFI, নতুন crate ছাড়া, SDK layout compile-time assert 64/48/144) — crash হলেও runtime child orphan হয় না; CI test-এ job drop করে child মরা প্রমাণিত। P4: Memory Explorer-এ client-side JSON export (versioned payload) + ২ test। Windows-half: real `windows_foreground()` (user32) + `tests/test_windows_half.py` (guards সব OS-এ, real OS calls শুধু Windows runner-এ)। CI সবুজ: PR run 49803763922, main p1 49804869808, main MSI 49804869833 (artifact `AURA-Windows-MSI`)। Desktop tests 68/68। sandbox report-এর honesty text Job Object অবস্থা অনুযায়ী হালনাগাদ।
- **যা এখনো অসম্পূর্ণ/অযাচাইকৃত:** Tauri shortcut/overlay-র packaged-app runtime interaction; installed-app launch/shutdown ও packaged sidecar path; user-এর আসল OS keyring/account দিয়ে provider/live-call test; Windows Job Object-এর বাইরে restricted-token isolation; daily memory-informed web picks; phone remote; dedicated local STT ও wake-word; MSI/install proof-ও এই branch-এ নেই। Gemini/Grok real calls user-controlled harness/secret run-এর অপেক্ষায়। npm audit clean (0 vulnerabilities) — pinned Vite/Vitest remediation সম্পন্ন।
- **PR #10 (2026-12-16) — dashboard + P7 MSI apply/e2e:** নতুন `features/dashboard` — রানটাইম/provider/মেমরি/নীতি KPI tile, স্মৃতি-বিন্যাস bar, live যাচাই তালিকা, Bengali অঙ্ক; শুধু HealthProbe(deep)+MemoryManage পড়ে, ব্যর্থতা ব্যর্থতাই দেখায় (সবুজ শূন্য নয়) +৬ test → UI 74/74। P7: `installer/updater.py`-এ `msiexec_command`/`msiexec_apply` (`/qn /norestart /l*v`, injected runner, non-zero → `E_UPGRADE_REFUSED` rollback-point-intact সহ) +৫ test → updater 26/26। **CI-তে আসল e2e:** windows-installer workflow নির্মাণ-পরবর্তী MSI সত্যিকারের Windows runner-এ silent install **ও** uninstall করে (exit 0/0) — roadmap-এর "MSI apply end-to-end" এখন প্রমাণিত। Runs: PR 49826048115, main p1 49827108132, main MSI 49827108153।
- **PR #13 (2026-12-16) — P5/P6 আসল Windows backend প্রমাণিত:** CI runner-এ আসল WinForms window তৈরি করে `WindowsUiaBackend` দিয়ে পুরো `Uia.click` path (নামে খোঁজ → describe → আসল InvokePattern) — click-এ button label বদলেছে, মানে সত্যিই কাজ করেছে; নাম না থাকলে জোরালো refusal। P6: `WindowsOcrBackend` (Windows.Media.Ocr via `winsdk`) OS font-এ আঁকা PNG-তে "AURA OCR 42" পড়েছে + `ContextExtractor` দিয়ে end-to-end (`kind=ocr`)। CI `pywinauto`+`winsdk` শুধু এই test-এর জন্য ইনস্টল করে — `requirements.lock` ও frozen runtime অক্ষত (প্যাকিং আলাদা ধাপ)। Runs: PR 49837087031, main p1 49838218014, main MSI 49838218049।
- **PR #15 (2026-12-16) — P7 release hardening:** নতুন `RELEASE.md` — release checklist, SLO টেবিল (merge safety, MSI install 100%, ৭-দিনের high/critical patch, orphan ০, replay ০ — প্রতিটির measurement সহ), dependency advisory review (দুই pinned dep `cryptography==51.0.1`/`jsonschema==4.26.0` = **০ known vulnerability**, PyPI/OSV feed), rollback procedure ও GHSA publish steps। windows-installer workflow-এ **optional signtool signing step** — শুধু secret থাকলে SHA-256+timestamp sign ও verify করে, না থাকলে skip line দিয়ে আগের মতো unsigned MSI যায় (কখনো নকল pass নয়)। Secret hygiene: workflow-এ একমাত্র secret `GEMINI_API_KEY` (user-run smoke)।
- **PR #16 (2026-12-16) — Phase B: provider frozen runtime-এ প্যাকড:** `requirements.lock`-এ `pywinauto==0.6.9` + `winsdk==1.0.0b10` (win32 marker — Linux dev install অক্ষত থাকে), PyInstaller `--collect-all winsdk`, আর **নতুন self-test step**: ঠিক নির্মাণের পর `aura-runtime.exe` নিজে থেকে দুই provider import করে (`AURA_SELFTEST=1`) — "ফাইল তৈরি হয়েছে" নয়, "ফাইলে provider আসলে আছে" — উভয় workflow-এ (windows-p1 + installer, তাই MSI-তেও যাওয়া বিট প্রমাণিত)। `gen_sbom` এখন marker-strip করে; SBOM regen; advisory script চারোটি pin-ই দেখাচ্ছে ০ known vulnerability।
- **PR #19 (2026-12-17) — P7 version-rollback e2e (আসল msiexec):** CI দুইটা MSI বানায় (টুকরো নয় — version bump করে দ্বিতীয় build), তারপর `scripts/msi_rollback_e2e.py` **৭ ধাপে** সত্যিকারের Windows Installer-এর বিরুদ্ধে যাচাই করে: পুরনো install → স্বাক্ষরিত upgrade (পুরনো ProductCode মুছে যায়, ঠিক একটা entry) → **সফল upgrade-এর পর rollback = MSI-র নিজের downgrade-guard দিয়ে refused** (নিচের ভার্সন চুপচাপ বসে না) → raw msiexec downgrade-ও non-zero → ঠিক hash-সহ ভাঙা package → `E_UPGRADE_REFUSED` + rollback point অক্ষত → `rollback()` **keep করা আসল ফাইল দিয়ে** পুনঃ-apply → uninstall শূন্য entry। এর সাথে **দুইটা আসল কারণও ধরা ও ঠিক হলো:** (ক) আগে `rollback()` ফাঁকা path (`Path("")`) পাঠাত — আসল msiexec তা আটকাত; এখন `UpdateState`-এ `current_package`/`previous_package` track হয় ও ঠিক ফাইলটি re-apply হয় (+৩ test → **updater 29/29**)। (খ) প্রথম CI run-এ প্রমাণ হলো Tauri-র **default `allowDowngrades: true`** — আমাদের tauri.conf-এ key ছিল না, তাই পুরনো MSI নিঃশব্দে নতুন ভার্সন ঢুকে পড়ত (আমাদেরই "downgrade is never an update" নীতির বিপরীত)! এখন `bundle.windows.allowDowngrades: false` — টেমপ্লেটে DowngradeErrorMessage branch চালু, e2e লগে আসল refusal message-ও যাচাই হয়। Driver নিজেই `::error` annotation দেয়; কোনো repo-তে secret নেই (throwaway key)।
- **PR #20 (2026-12-17) — P1 composition root (gap G1):** নতুন `runtime/myagent/wiring.py` — packaged startup-এ এখন আসল backend inject হয়: `WindowsUiaBackend` + আসল foreground check (user32), `WindowsCaptureBackend`, `WindowsOcrBackend`, `PlaywrightBackend`, একটাই shared `PolicyEngine` (executor ও runtime একই engine — approval একজন মিন্ট করে অন্যজন verify করে)। কোনো backend না থাকলে default fail-closed + `WiringReport.degraded`-এ কারণ — কখনো নকল success নয়। `packaged_entry.py` এখন শুধু `build_runtime()` কল করে ও wiring summary ছাপে। Lock-এ যোগ `mss==10.2.0` + `pygetwindow==0.0.9` (০ vuln) — frozen app এখন সত্যিই window capture পারে; SBOM regen। Tests: `test_wiring.py` (৫টা — degrade + wired + one-engine) ও runner-চালানো `test_wiring_windows.py` (প্রতিটা আসল class inject হয়েছে কিনা)। সৎ বাকি: packaged browser-এ playwright lock-এ নেই (dev/CI-তে আছে), audio backend নেই (pycaw/device), voice→command bridge, Settings/Skills UI — gap-analysis অনুযায়ী পরবর্তী।
- **PR #21 (2026-12-17) — voice→command bridge (gap G3):** VoicePanel-এ প্রতিটি **user** transcript line-এ «কমান্ড হিসেবে পাঠান» — স্পষ্ট প্রতি-কমান্ড নিশ্চয়তা, ঠিক যেই `UserCommand` IPC Command Center ব্যবহার করে সেটাই (policy/approval bypass নেই); transcript Google Live API দিয়ে আসে বলে **সবসময় `untrusted_source: true`**। Assistant line-এ কোনো command button নেই (কথোপকথন আলাদাই থাকে)। ফল card-এ state (Bengali), পরিকল্পনার ধাপ, blocked/denied, **ApprovalCard দিয়ে approve/reject সরাসরি ওখানেই** (ConfirmResult), evidence, ব্যর্থতায় `role="alert"`। Session/persona ঐক্যবদ্ধ (ঐক্যসহ Command Center-এর default persona)। Header copy সৎ: কাজ চালাতে bridge লাগবে, একই নীতি প্রযোজ্য। +৩ নতুন test (untrusted payload, approval decide, refusal alert) → **UI 77/77** + typecheck + build ✓।
- **PR #22 (2026-12-17) — Phase 3: window + keyboard/mouse verbs:** contract 14→**20 verbs** (model JSON → `gen_contracts.py` regen; `audit.sh`-এর count/path ও health-এর hardcoded `==14` এখন contract-driven) — `focus_window`/`move_window`/`scroll` **R1** (বিনা অনুমোদনে, voice-ও ব্যবহার করতে পারে), `close_window`/`type_keys`/`click_at` **R2** (CONFIRM — মানুষ ছাড়া এক স্ট্রোক/ক্লিকও যায় না); untrusted (voice/page) R2+ লেখা আগের মতোই DENY। নতুন `windows_input.py` — ADR-011 অনুযায়ী injected backend: সাদা-মাত্রায় substring match, ০/একাধিক match → কখনো guess নয়, backend ছাড়া `E_TOOL_FAILED` (কখনো fake success নয়); click/scroll আগে target window focus করে তবেই পিক্সেল-হিসাবে যায়। Wiring-এ `inputs` যোগ (packaged app-এ কাজ করবে), verifier-এ প্রতি verb-এর evidence shape, SBOM regen (2 importer list)। Tests: fake-input backend দিয়ে **+১০** (approval-gated keystroke/close, অন্য window-এ click নিষেধ, untrusted deny, guess-নিষেধ, health partial-registry guard) → suite **exit 0**, `audit.sh` **11/11** ✓। Honest leftover: real OS calls CI-তে চলে না (ADR-011-এর boundary — Windows runner ছাড়া)।
- **PR #23 (2026-12-17) — E_TIMEOUT fix (ব্যবহারকারীর স্ক্রিনশট থেকে):** Command Center «প্ল্যান করো» ও voice «কমান্ড হিসেবে পাঠান» দুটোতেই `E_TIMEOUT` — কারণ Rust bridge **প্রতিটা op-এ hardcoded ১৫ সেকেন্ড** deadline পাঠাত, কিন্তু UserCommand-এর LLM plan কলের নিজস্ব socket timeout ৪৫ সেকেন্ড → Python `wait_for(15s)` আগেই কাটাত। Fix: `deadline_ms_for(op)` map — **UserCommand/ConfirmResult = ৬০ সেকেন্ড**, বাকি সব ১৫ই (webview থেকে budget বাড়ানো যায় না, Rust-ই মালিক)। UI-তে সংযোগ-সংক্রান্ত সৎ Bangla hint (`errorHint`: E_TIMEOUT → নেটওয়ার্ক/API key দেখে আবার চেষ্টা; E_RUNTIME_DOWN → অ্যাপ রিস্টার্ট) — আগে message ক্রস হত না (Rust শুধু code পাঠায়) বলে UI ফাঁকা দেখাত। Tests: Rust `cargo test --lib`-এ deadline map-এর ২টা unit test (CI proof), TS `errorHint` test → UI **78/78**, typecheck + build ✓।
- **PR #24 (2026-12-17) — Phase 4: screen pipeline end-to-end (gap G2 CLOSED):** আগে পর্যন্ত capture/OCR backend wired ছিল কিন্তু **কোনো কাজে পৌঁছাত না** — contexts জমা হত ব্যবহার হত না, UI-তে window capture ছিল না। এখন পূর্ণ loop **সম্মতি → window → capture → OCR → untrusted plan context → ফলাফল**: Command Center-এ «স্ক্রিন কনটেক্সট ব্যবহার করো» checkbox + window input; `UserCommand` payload-এ `use_screen_context`/`screen_window` (ipc contract regen; XOR-ভাঁজে consent বা window ছাড়া **E_SCHEMA_INVALID**, backend ছাড়া **E_TOOL_FAILED** — কখনো অন্ধ plan নয়)। Runtime: broker-এর runtime-owned token দিয়ে `broker.capture` → `extractor.extract` (OCR) → `inbox.admit` (redaction+injection scan) → `contexts` (bounded 20) → plan-এ `<untrusted>` block হিসেবে (screen text কখনো R2+ ধাপ author করতে পারে না — memory-এর মতোই নীতি, test সহ)। Result-এ `screen:{window,kind,chars,untrusted,suspicious}` দেখায়; UI hint বলে নীতি। Tests: **+৭** (capture spy, schema/backend fail-loud, side-effect deny, pipe end-to-end, contract accept/reject, CC payload+UI×2) → suite **exit 0**, UI **81/81**, `audit.sh` **11/11** (node_modules exclude fix সহ) ✓।
- **Active branch `arena/cf536564-aura-v7-agent` — desktop presence/PTT slice:** AURA-র নিজস্ব near-black/cyan visual system ও responsive workspace (Stonic logo/art/code কপি নয়); CSS avatar এখন voice-state sync করে। আলাদা 300×124 always-on-top transparent companion webview আছে, কিন্তু default hidden এবং Settings-এ explicit opt-in; close button থেকে hide করা যায়, motion-reduction সম্মান করে। Global PTT-তে native plugin-এর allowlisted shortcut, press/release event, in-memory registration ও overlay state যুক্ত; সক্রিয় voice session না থাকলে key কেবল overlay event দেয়। VoicePanel সব view-এ mounted থাকে কিন্তু view-এর বাইরে hidden, তাই session চলমান থাকলে shortcut event পায়; PTT mode-এ session শুরুতেই audio track muted, hold-to-unmute, release-to-mute। Browser preview-তে native shortcut/overlay disabled; shortcut/overlay state AURA বন্ধ হলে reset। Windows run **50100214391**-এ Rust formatting, MSVC host compile ও native Rust tests PASS; packaged UI এখনও যাচাই বাকি, তাই feature map-এ “setup দরকার” বলে চিহ্নিত। Daily web brief ও phone remote এখনো “এখনো নেই”।
- **G4 Settings/provider slice (active branch):** Gemini + Grok key add/status/remove native Tauri command দিয়ে OS credential store-এ; status boolean মাত্র, key ফেরত পড়ার IPC নেই। Gemini Live একই keyring account ব্যবহার করে; sidecar launch-এর জন্য keyring read `Zeroizing<String>`-এ থাকে; child process startup-এ `GEMINI_API_KEY` ও `XAI_API_KEY` environment পায়। Planner-এর environment launch-time, তাই UI key save/remove-এর পর AURA restart-এর notice দেখায়। Character page বিদ্যমান তিনটি reviewed persona-র style-only picker। Current UI proof: typecheck + build ✓, **93/93** frontend tests ✓; `npm audit` 0 vulnerabilities; `agent/audit.sh` 11/11 PASS। Windows CI **50100214391** full Python/named-pipe/Playwright, frontend, cargo fmt, frozen-runtime, MSVC compile ও native tests PASS। Local Python run Chromium না থাকায় real-Playwright test ব্যর্থ, বাদে pass। Installed-app launch ও real keyring/provider calls NOT TESTED।
- **গ্রাফিক্যাল হোম ওয়ার্কস্পেস + সাইড চ্যাট (active branch):** PR #26-এর screenshot-inspired home (YOUR WORLD globe, module nodes + connectors, avatar stage, Visual Hub) এই ব্রাঞ্চে cherry-pick করে তিনটা নতুন জিনিস যোগ — (ক) **অ্যানিমেশন**: staggered panel entrance, connector-এ data-flow pulse, globe orbit sweep, starfield/orbit/avatar breathing, voice-channel pill (connecting/active অবস্থা অনুযায়ী) — সবই CSS-only এবং `prefers-reduced-motion` guarded; (খ) **সাইড চ্যাট বক্স** (`HomeChat`): VOICE ট্যাবে SYSTEM READY greeting + টাইপ/সেন্ড, উত্তর শুধু runtime-এর আসল UserCommand রেসপন্স থেকে (plan verdict count, blocked steps, approval হলে Command Center-এর পথনির্দেশ, error code হূবহু), MOCK mode-এ স্পষ্ট চিপ; NOTES ট্যাবে পড়ার মতো সংরক্ষিত নোট; লাইভ ভয়েস এক ক্লিক দূরে (inline toggle)। +9 UI test → **106/106**, typecheck/build ✓, `npm audit` 0, `audit.sh` 11/11, Python 253 passed +8 skipped (Chromium-ভিত্তিকটা CI-তে চলে)।
- **পরের বড় ধাপ:** packaged-app UI interaction ও MSI install proof; daily consent/memory-informed web picks; phone remote (explicit local/remote permissions); separate STT/wake-word consent; restricted-token isolation beyond Job Object। User-side: `GEMINI_API_KEY` live smoke-এর জন্য নিজের GitHub secret + Run, signing certificate, installed-app acceptance।
- **AURA v7.1 Phase 0 — source audit (2026-12-18):** মাস্টার ডেভেলপমেন্ট প্রম্পট অনুযায়ী পুরো রিপোর অডিট সম্পন্ন (contracts,40টি runtime মডিউল, Rust host, React UI, 253 pytest + 111 vitest, ADR-001..024) ও তিনটি ফেজ-০ ডকুমেন্ট তৈরি: `AURA_V7_1_IMPLEMENTATION_PLAN.md` (সব ক্ষমতার COMPLETE/PARTIAL/MISSING/NOT_CONNECTED শ্রেণিবিন্যাস + প্রমাণসহ), `AURA_V7_1_FILE_CHANGE_MAP.md` (কোন ক্ষমতায় কোন ফাইল বদলাবে + contract-first verb প্রোটোকল), `AURA_V7_1_TEST_PLAN.md` (TEST 1–14/A–L acceptance traceability + নতুন টেস্ট তালিকা)। সবচেয়ে বড় সত্যিকারের গ্যাপ তিনটি: **`open_app` আসলে launch করে না** (host-side launcher নেই, verifier সৎভাবে "uncertain" বলে), **`set_volume`-এর audio backend wired নেই** (pycaw/device ছাড়া production-এ সবসময় fail-loud), **web research/search একেবারে নেই**; পাশাপাশি WhatsApp (official API ছাড়া), Messenger, settings/battery/network verbs, আর live voice session-এর tool calling এখনো NOT_CONNECTED। Phase 1+ এই ম্যাপ অনুযায়ী এগোবে; কোনোটিই মোকা-সাক্সেস ছাড়া নয়।
- **AURA v7.1 Phase 1 — error recovery + action audit ledger (2026-12-18):** নতুন `orchestration/recovery.py` — retryable ত্রুটি মাত্র **একবার** আবার চেষ্টা করতে পারে, এবং তখনই যখন contract বলে verbটি idempotent বা R0/R1 (পুনরাবৃত্তি নিরাপদ); policy-deny/schema-ভাঙা/verify-fail কখনো retry হয় না, completed step কখনো দ্বিতীয়বার চলে না — `Runtime._run_with_recovery` তিনটি execution site-এই wired (ALLOW-loop, approval prefix, approved action)। নতুন `diagnostics/audit.py` — `actions` টেবিল এখন সত্যিকারের ledger: প্রতিটি row-তে args-এর **sha256 digest** (আগে সবসময় খালি `""` যাচ্ছিল), ব্যর্থ step-ও `FAILED` row পায় (আগে শুধু success-ই লেখা হতো), আর **মানুষের approve করা action-টি আগে `actions`-এ কোনো row পেত না** — এখন `approval_id` সহ row আছে; raw args (ফাইলের লেখা, message body) কখনো DB-তে যায় না (শুধু digest)। +১০ নতুন টেস্ট (`test_recovery.py` ৫, `test_audit.py` ৫) → স্যুট **২৬৩ passed** +৮ skipped +১ deselected; `audit.sh` **১১/১১**; typecheck/build/vitest **১১১/১১১**, `npm audit` 0। বাকি রইল (কারণসহ): per-step `TaskProgress` push event — IPC-তে এখনো server→client push channel নেই (contract + Rust + TS তিন পাশ লাগবে); `diagnostics/telemetry.py` — provider token/latency counters। উভয়ই `AURA_V7_1_FILE_CHANGE_MAP.md`-তে তালিকাভুক্ত।
- **AURA v7.1 — ফেজ-০ চার গ্যাপ ফিক্সড (2026-12-18):** (১) **`open_app` এখন সত্যিকারে launch করে** — নতুন `tools/apps.py` (`AppLauncher` + `WindowsLauncher`): allow-list-এর path দিয়ে `subprocess.Popen([path])` (shell নেই, caller-controlled string command-line-এ যায় না), ~৩ সেকেন্ড অপেক্ষায় ctypes `EnumWindows` দিয়ে window title; evidence `{exe_id,pid,path,window_title,launched}`, verifier এখন `pid>0 ∧ launched ∧ title` হলে **ok** (আগে সবসময় uncertain), `start_uri` শুধু `ms-settings:` গ্রহণ করে; (২) **audio/status/radio backend** — `SystemControl` duck-typed (legacy callable + নতুন object API), `PycawBackend` (IAudioEndpointVolume, import প্রথম use-তে — construction ফ্রি), নতুন `get_volume`/`set_mute`, নতুন `status.py` (`get_system_status`: battery 255→`null` কখনো বানো না, disk/shutil, RAM/GlobalMemoryStatusEx, CPU/GetSystemTimes delta, network/wininet; `open_windows_settings` → নির্দিষ্ট ms-settings map), নতুন `radio.py` (`set_wifi_state`/`set_bluetooth_state` → winsdk Radio API, **set পর read-back**, Windows নিষেধ করলে কারণসহ fail; CI-তে radio নেই → সৎ refusal); lock-এ `pycaw==20260927`, `comtypes==1.5.0`, `psutil==7.2.2` (win32 marker); (৩) **লাইভ web research** — নতুন `runtime/myagent/research/`: keyless DuckDuckGo HTML (`search_web`) + Bing news RSS (`get_latest_news`, আসল `pubDate`), প্রতিটি row-তে বাধ্য http(s) URL (না থাকলে drop), `AURA_RESEARCH_FIXTURE` দিয়ে offline test; `handle_command`-এ **citation-locked summarizer seam** (একটি bounded `router.complete` ≤৬০০ টোকেন, শুধু fetched rows থেকে বাংলা উত্তর `[n]` সহ; model/provider না থাকলে `answer:null` — raw rows + URL ই UI-তে দেখানো থাকে, কখনো বানো খবর নয়; ADR-026); (৪) **মেসেজিং + voice tools** — WhatsApp এখন `wired="cloud_api"`: নতুন `CloudApiBackend` (urllib, `WHATSAPP_TOKEN`+`WHATSAPP_PHONE_NUMBER_ID` ছাড়া সংক্ষেপে refusal), নতুন `messenger` channel contract-এ (Meta app review না আসা পর্যন্ত honest refusal), নতুন `search_contact` (০ মিল → fail, একাধিক → `exact:false` + তালিকা, কখনো guess নয়); voice-এর জন্য নতুন IPC op **`ToolInvoke`** (মোট ১০ op) — relay এখন ৮টি R0/R1 tool declare করে (`open_app, set_volume, get_volume, set_mute, get_system_status, open_windows_settings, search_web, get_latest_news`), `toolCall` → `ToolInvoke` → একই `PolicyEngine.decide(untrusted_source=True)`: R0/R1 চলে, R2+ `E_UNTRUSTED_INSTRUCTION`-এ নিষিদ্ধ, **voice path-এ approval mint হয় না** (ADR-025; ADR-022 amended); contract **২৯ verb / ১০ op / ১২ approval** (সব regen, audit.sh verb-check model-driven)। **গেট:** pytest **289 passed** + ৮ skipped + ১ deselected (নতুন `test_v71.py` ২৬টি), `audit.sh` **১১/১১**, typecheck, vitest **112/112**, `vite build`, `npm audit` 0। **এখানে যা verify হয়নি (দাবি করা হয় না):** বাস্তব Windows device-এ pycaw volume read-back, বাস্তব radio hardware, Cloud API তে আসল WhatsApp send, live DDG/Bing fetch, এবং live Gemini `toolCall` — এগুলো windows-latest CI / manual smoke-এ চলবে; `voice/stt.py` (wake word) এখনো নেই।
- **v7.1.1 — পাইপ/YouTube/Settings ফিক্স (2026-12-18, ইউজার প্যাকেজড-অ্যাপ রিপোর্ট):** ① কারণ ছিল —
  Windows pipe-এর **লেখা/পড়া** ধাপগুলো `E_RUNTIME_DOWN` ছাড়া যেত (open-এর মতো retry ছিল না), তাই
  `os error 233`-এর অমসৃণ স্ট্রিং UI-তে error code হিসেবে ফুটে এসেছে; ফিক্স = write/read-ও এখন
  `E_RUNTIME_DOWN: …` + ৪ সেকেন্ড ready-window retry, আর `tauriTransport`-এ codeless rejection থাকলে
  সবসময় `E_RUNTIME_DOWN` (কাঁচা Win32 স্ট্রিং কখনো code নয়) → UI বন্ধুত্বপূর্ণ বাংলা ইঙ্গিত দেয়।
  ② নতুন **`open_url`** verb (R1, কন্ট্রাক্ট ৩০টি) — শুধু http/https, সিস্টেম ডিফল্ট ব্রাউজারে খোলে
  (ইউটিউবসহ; ভয়েস-রিলেতেও declared, TEST 2); `file:`/`javascript:` = E_SCHEMA_INVALID।
  ③ `open_windows_settings`-এ `section` এখন ঐচ্ছিক — না দিলে Settings হোম (`ms-settings:`) খোলে;
  shell door-এর URI অনুমতি এখন `ms-settings:`/`http://`/`https://` (লক্ষ্য-নিরাপদ)।
  Gates: pytest 291 passed/8 skipped/1 deselected; audit.sh 11/11; vitest 113; typecheck clean;
  build css 104.16 kB/js 265.69 kB; npm audit 0। **বাস্তব উইন্ডোজ হার্ডওয়্যারে যাচাই বাকি**
  (স্যান্ডবক্সে নয়) — CI Windows job-এ `cargo test` চলে (নতুন transport test সহ)।
- **v7.1.2 — ২০-সেকেন্ড নীরব-কাটার ফিক্স (2026-12-19, ইউজার স্ক্রিনশট রিপোর্ট):** নতুন MSI-তে
  "ইউটিউব খোলো" দিলে বন্ধুত্বপূর্ণ `E_RUNTIME_DOWN` এসেছিল অথচ SYSTEM READY সবুজ — কারণ উইন্ডোজ
  পাইপ-ওয়ার্কারের dispatch-ঘড়ি **সমতল ২০ সেকেন্ড** ছিল, আর UserCommand-এর envelope budget ৬০ সেকেন্ড
  (provider socket ৪৫ সেকেন্ড পর্যন্ত বৈধ)। ২০ সেকেন্ডে worker চুপচাপ লাইন কেটে দিত → হোস্ট খালি লাইন
  parse করতে না পেরে E_RUNTIME_DOWN দেখাত (HealthProbe ১৫ সেকেন্ড < ২০ তাই chip সবুজ — ঠিক সেই মিথ্যা
  চিত্র)। ফিক্স: worker ঘড়ি এখন envelope `deadline_ms + ২ সেকেন্ড slack` (clamp ৫..৯০; deadline না থাকলে
  runtime-ডিফল্ট ১৭ সেকেন্ড), আর timeout-এ নীরব কাটার বদলে **সৎ `E_TIMEOUT` উত্তর** (id echo, retryable,
  warning লগ) — UI এখন "সময় শেষ হয়েছে" দেখায়, মিথ্যা "রানটাইম চালু নেই" নয়। নতুন
  `tests/test_pipe_dispatch_timeout.py` (৩ টেস্ট)। বাগটি শুধু উইন্ডোজ-পাথে ছিল (Linux CI + Windows CI-র
  HealthProbe exchange দুটোই ২০ সেকেন্ডের নিচে) — তাই আগে ধরা পড়েনি।
  Gates: pytest **294 passed**/8 skipped/1 deselected; audit.sh 11/11; vitest 113; typecheck clean;
  build css 104.16 kB/js 265.69 kB; npm audit 0।
- **v7.1.3 — লোকাল-ফার্স্ট ইন্টেন্ট (2026-12-19, ইউজার স্ক্রিনশট রিপোর্ট):** key সংরক্ষিত থাকও
  "ইউটিউব খোলো"/"open youtube" `E_TIMEOUT` দিচ্ছিল — কারণ সহজ কমান্ডও ক্লাউড প্ল্যানারকে ডাকছিল, আর
  সেই endpoint নেটওয়ার্ক থেকে পৌঁছানো যাচ্ছিল না (YouTube খোলার জন্য AI-এর দরকারই নেই!)। ফিক্স =
  `orchestration/local_intents.py`: পুরো বাক্য খাঁটি target-এ নামিয়ে এলে (ইউটিউব/লিংক/সেটিংস/স্ট্যাটাস,
  বাংলা+ইংরেজি imperative অনুমোদিত) **বিনা নেটওয়ার্কেই** এক-ধাপের প্ল্যান — তবু সেই পুরনো policy-gate
  দিয়েই (R0/R1 মাত্র, `provider: "local"`)। কঠিন বাক্য ("ইউটিউবে গিয়ে ভিডিও দেখাও" ইত্যাদি) ইচ্ছাকৃতভাবে
  মডেলের কাছেই যায় — ভুল-মিল নয়, নিরাপদ পাশ হলেই। ADR-027। নতুন `tests/test_local_intents.py` (৪)।
  Gates: pytest **298 passed**/8 skipped/1 deselected; audit.sh 11/11; vitest 113; typecheck clean;
  build css 104.16 kB/js 265.69 kB; npm audit 0।
- **v7.2.0 — লেখা/কথা থেকে সত্যিকারের PC-কন্ট্রোল (2026-12-19, ইউজার রিপোর্ট "নতুন বিল্ডেও ইউটিউব ওপেন কর কাজ করেনি"):** তিনটি আসল গর্ত পাওয়া গেছে ও বন্ধ হয়েছে —
  **(১) প্রাকৃতিক বাক্য পাতালে পড়ছিল:** "তুমি ইউটিউব ওপেন কর"/"প্লিজ ইউটিউব খুলে দাও"-এর মতো স্বাভাবিক
  বাক্যে সর্বনাম/ভদ্রতা-শব্দ থাকায় খাঁটি-মিল হারাত → অচল ক্লাউড মডেলে পড়ে যেত। এবার dress-word তালিকা
  বিস্তৃত + "না" থাকলে কোনো লোকাল কাজই হবে না (নিরাপদ দিক)। **(২) ভয়েস স্ক্রিনে লিখে কমান্ড দেওয়ার
  কোনো বাক্সই ছিল না** — এখন আছে (typed = trusted UserCommand; voice-transcript = আগের মতো untrusted)।
  **(৩) ভয়েস AI "পারি না" বলত যদিও টুল ছিল** — প্রম্পট এখন টুল-তালিকা সহ আদেশ দেয় "tool আছে, call করো,
  অক্ষমতা দাবি কোরো না"। নতুন ভার্ব (ADR-028, সব R0/R1, একই গেট): `adjust_volume` (সাপেক্ষ ভলিউম —
  "ভলিউম কম করো" = −২০), `play_youtube` (গানের নাম → DDG-তে ইউটিউব লিংক খুঁজে খোলে, না মিললে সার্চ পেজ;
  কোন পথ চলেছে evidence-এ), `list_browser_tabs` (ব্রাউজার ট্যাব-শিরোনামের তালিকা, পড়া-মাত্র)। লোকাল
  ইন্টেন্টে যুক্ত: ভলিউম (কম/বাড়া/মিউট/সংখ্যা), গান ("রূপসাগর গান চালাও"), ট্যাব ("ট্যাবগুলো দেখাও")।
  VOICE_TOOLS-এও তিনটি যুক্ত। **সীমা (সৎ):** ট্যাবের *ভেতরের লেখা* বা স্ক্রিন-ছবি দেখে AI-ব্যাখ্যা এখনো নেই
  (ব্রাউজার-এক্সটেনশন/ভিশন লাগবে); সেটিংসের ভেতরে ক্লিক (R2) অনুমতি ছাড়া হবে না — নীতিমালা অপরিবর্তিত।
  Gates: pytest; audit.sh; vitest (VoicePanel ১৩); typecheck; build; npm audit — নিচে PR-এ।
- **v7.5.0 — প্যাকেজড ভয়েস → সত্যিকার PC-কাজ (2026-12-19, master prompt P0 / "ok boss done"):**
  প্যাকেজড Gemini Live টোকেনে এখন সুরক্ষিত ১৪টি R0/R1 টুল-ডেক্লারেশন (gen_contracts → contracts/voice_tools.json,
  Rust-এ include_str — setup এখনো একবারের + লকড, key এখনো keyring-এ)। ভয়েসে toolCall → IPC ToolInvoke
  (untrusted: R2+ প্রত্যাখ্যাত) → toolResponse → মুখে সৎ উত্তর; UI-তে 🔧 অ্যাকশন-লাইন।
  টেস্ট: vitest 115→**119** (টুল-রাউন্ডট্রিপ/পলিসি-রিফিউজাল/ক্যানসেলেশন), pytest 328→**৩২৯**, audit 88→**৯০ পাস**,
  Rust-টেস্ট CI-তে (নাম-সেট পিনড)। অডিট ডকুমেন্ট: DEEP_AUDIT_REPORT / BUG_TRACKER / FEATURE_COMPLETION_MATRIX /
  SECURITY_AUDIT_REPORT; ইউজারের রিপেয়ার-PAC অনুযায়ী audit.sh গৃহীত। ADR-031।

- **v7.6.0 — Wi-Fi দেখা/যোগাযোগ + চ্যাট-স্পষ্টতা (2026-12-19):** নতুন `list_wifi_networks`
  (R0, ভয়েসে বলা যায়; netsh `show networks` পার্স — SSID/signal/security + `show interfaces`
  থেকে connected SSID) ও `connect_wifi` (R2 approval card; **শুধু Windows-এ saved profile**,
  অচেনা SSID → সৎ refusal "একবার Windows-এর Wi-Fi মেনু থেকে join করো — পাসওয়ার্ড Windows-এর
  কাছেই থাকে"; পাসওয়ার্ড এই কোডবেসে কোথাও নেই; netsh fixed-argv `shell=False` 15s;
  evidence read-back)। লোকাল ইনটেন্ট: "কোন কোন ওয়াইফাই আছে", "…তে কানেক্ট করো" (নামসহ);
  খালি "ওয়াইফাই কানেক্ট করো" আগের settings-প্রবাহেই থাকে। হোম-চ্যাটে স্ক্রিনশট এখন
  **ইনলাইন ছবি** (Tauri asset protocol) + **⏺️ রেকর্ডিং-ইঙ্গিত** চলাকালীন; স্মৃতি
  **সম্পাদনা** যাচাই-টেস্টসহ (মডেলের MemoryWrite plan-এ কখনো নিজে ঢোকে না — নীতি অপরিবর্তিত)।
  ভয়েস tool সেট = **১৫** (১৪ + list_wifi_networks; connect_wifi ইচ্ছাকৃতভাবে ভয়েসে নেই —
  R2 কার্ডই যথেষ্ট)। Model **৩৯ verbs** / ১০ op। Gates: pytest **334** · vitest **116** (19 files) ·
  audit.sh **90/0/1** · typecheck · build · smoke_e2e 6/6 · dev-bridge 11/11 — সব Linux-স্যান্ডবক্সে;
  **Windows-লাইভ (netsh/Wi-Fi hardware) যাচাই বাকি**। ADR-032।
- **v7.7.0 — মানুষের মতো স্মৃতি (2026-12-19):** (১) **স্বয়ংক্রিয় স্মরণ** — ব্যবহারকারীর
  নিজের লেখা প্রশ্নে (untrusted নয়) AURA নিজেই সাদা করা স্মৃতি খুঁজে ব্যবহার করে
  ("আমার নাম কী" → "হৃদয়"); শুধু **সম্মতিপ্রাপ্ত user_explicit** স্মৃতি, শব্দ-মিলে
  স্কোর (কখনো অনুমান নয়); **স্ক্রিন-টেক্সট (untrusted) কখনো স্মরণ চালাতে পারে না**;
  উত্তরে "🧠 মনে আছে: …" লাইনে কোন স্মৃতি ব্যবহার হলো তা দেখায়। (২) **"মনে রাখো …"**
  → `remember_memory` (R1) — শুধু ব্যবহারকারীর স্পষ্ট বাক্যে; **মডেল নিজে থেকে কখনো
  মনে রাখতে পারে না** (planner-এ বাধ্যতামূলক ফ্রেজ-গেট, টেস্টসহ)। (৩) **"ভুলে যাও …"**
  → `forget_memory` (R2 কার্ড) — একটিমাত্র নিখুঁত মিল না হলে সৎ refusal (কখনো
  অনুমান নয়)। Model **৪১ verbs** / ১০ op / ১৬ approval; voice সেট অপরিবর্তিত (১৫ —
  স্মৃতি-লেখা ইচ্ছাকৃতভাবে ভয়েসে নেই)। Gates: pytest **339** · vitest **127** (19) ·
  audit.sh **90/0/1** · typecheck · build · smoke_e2e · dev-bridge 11/11। ADR-033।
- **v7.8.0 — Windows অটোমেশনের গভীরতা (2026-12-19):** (১) **রেকর্ডিং আগে থামানো** —
  হোম-চ্যাটের ⏺️ বারে "⏹️ থামাও" বোতাম; ডেস্কটপ-হোস্টের নতুন Tauri command
  `mark_recording_stop` AURA_HOME-এ একটি marker ফাইল লেখে (রানটাইম ব্যস্ত থাকলেও চলে —
  আলাদা প্রসেস), রেকর্ডার ফ্রেমের মাঝে marker দেখে **সৎ আসল সময়সহ** থেমে যায়
  (`stopped_early: true`), marker পরিষ্কার হয়; টেস্টে আসল mp4 আরলি-স্টপ প্রমাণিত।
  (২) **প্লেব্যাক নিয়ন্ত্রণ** — `media_control` (R1, play_pause/next/previous/stop;
  user32 VK_MEDIA_* — global key, কিছু ছোঁয় না) — **ভয়েসেও** (ভয়েস সেট এখন **১৬**)।
  (৩) **ট্যাব** — `close_browser_tab` (R2 কার্ড; ম্যানেজড ব্রাউজার, অচেনা ট্যাবে হেঁচকি) ও
  `switch_browser_tab` (R1; Chrome/Edge-এ Ctrl+Tab / Ctrl+Shift+Tab)।
  লোকাল ইনটেন্ট: "গান থামাও", "পরের গান", "আগের গান" (গানের নাম থাকলে আগের মতোই
  play_youtube)। Model **৪৪ verbs** / ১০ op / ১৭ approval। Gates: pytest **344** ·
  vitest **129** (19) · audit.sh **90/0/1** · typecheck · build · smoke_e2e ·
  dev-bridge 11/11। Windows-লাইভ যাচাই বাকি। ADR-034।
- **v7.4.0 — সত্যিকার ভিডিও রেকর্ড + ট্যাবের লেখা + স্ক্রিন-ব্যাখ্যা (2026-12-19, "ok boss start"):**
  `record_screen` এখন সত্যিকার **mp4 ভিডিও ফাইল** (২ মিনিট পর্যন্ত; imageio-ffmpeg 0.8.2 স্ট্রিমিং এনকোডার, না থাকলে সৎভাবে ১০ সে.-এর GIF + নোট)। বাউন্ড ২..১২০।
  **ট্যাবের ভেতরের লেখা:** `open_url`-এ `managed:true` → Aura-ব্রাউজার (Playwright Chromium, AURA_HOME/browser-profile — ইউজারের ক্রোম-প্রোফাইল অক্ষত)।
  `read_page` ট্যাব-রেফ ("current", tab id, শিরোনাম) থেকে লেখা পড়ে (২৪k অক্ষর, untrusted ট্যাগ); সাধারণ URL-এ আগের ফেচ-পাথই।
  `explain_screenshot` (**R2 CONFIRM**, ৩৭তম ভার্ব): ছবি শুধু AURA_HOME-এর .png থেকে (বা নতুন স্ক্রিনশট), Gemini inline_data / xAI image parts দিয়ে
  বাংলা বর্ণনা — "AI-উৎপন্ন" লেবেল সহ; প্ল্যানার টেক্সট-অনলিই থাকল। "স্ক্রিনে কি আছে" লোকাল intent; সম্মতি-সহ screen-context ফ্লো অগ্রাধিকার পায়।
  টেস্ট **৩২৮ পাস / ৮ স্কিপ** (৩১৭→৩২৮); audit 11/11; অ্যাপ-পরীক্ষা ১১৫/১১৫; বিল্ড css 104.54 kB / js 269.00 kB। ADR-030।

- **v7.3.0 — রানটাইম সেলফ-হিল + আবহাওয়া/স্ক্রিন-ক্যাপচার (2026-12-19, ইউজার স্ক্রিনশট "Runtime বন্ধ — safe mode"):**
  ইউজারের মেশিনে ইঞ্জিন (sidecar) না উঠলে অ্যাপ চিরকালের safe mode-এ বসে থাকত — কারণ তিনটি:
  (১) প্রথম spawn ব্যর্থ হলে বা ৩ বার মারা গেলে কোনো পুনরুদ্ধার ছিল না, (২) স্বাস্থ্য-পরীক্ষা একবারই হতো
  (PyInstaller-এর ধীর বুট মানেই "বন্ধ"), (৩) ↻ শুধু যাচাই করত, চালু করত না। ফিক্স: Rust supervisor এখন
  safe mode-এও ৩০ সেকেন্ড পরপর ধীরে পুনরায় চেষ্টা করে; নতুন `sidecar_restart` = ↻ জোর করে ইঞ্জিন পুনরায়
  চালু করে; ফ্রন্টএন্ড ৮ সেকেন্ড পরপর নিজেই যাচাই করে এবং ব্যানারে তা লেখে। নতুন ভার্ব (ADR-029, একই গেট):
  `get_weather` (R0 — wttr.in, keyless লাইভ আবহাওয়া, উৎস-URL সহ), `take_screenshot` (R1 — mss→PNG,
  শুধু AURA_HOME/screenshots-এ সেভ), `record_screen` (R2, ২–১০ সেকেন্ড GIF — approval-কার্ড সহ)।
  লোকাল ইন্টেন্টে যুক্ত: "আজকের আবহাওয়া কি"/"সাতক্ষীরার আবহাওয়া", "স্ক্রিনশট নাও", "স্ক্রিন রেকর্ড কর" (৬ সেকেন্ড),
  "ওয়াইফাই চালু/বন্ধ/কানেকশন করো" (R2 ধাপে approval-কার্ড), "গুগলে X সার্চ কর"। চ্যাটে ফল মানুষের ভাষায়;
  ভয়েস-প্রম্পট উষ্ণ মানুষের মতো কণ্ঠ + "সিস্টেম বন্ধ থাকলে সেটাই বলো"। Pillow 13.0.0 লকড (GIF)।
  **সীমা:** লম্বা mp4-রেকর্ড, ট্যাবের ভেতরের লেখা, AI-ভিশন — পরের ধাপ। Gates: pytest **317 passed**/
  8 skipped/1 deselected; বাকি গেট PR-এ।
- **অগ্রগতি বোঝার নিয়ম:** প্রতিটি Gate-এ `PASS`, `PARTIAL` বা `NOT TESTED` দেখুন; `PASS` মানে শুধু পাশে লেখা evidence পর্যন্ত যাচাই হয়েছে। কোনো সামগ্রিক শতাংশ নেই—scope-এর সব কাজের ওজন/estimate এখনো নির্ধারিত নয়।

## Run it

```bash
bash agent/audit.sh           # 11/11 contract, safety, policy, permission-matrix, and P5 gate checks — PASS
python3 -m pytest -q          # 218 runtime + installer + perception + browser + verifier + health + session + memory + persona tests (1 Windows named-pipe test skips off Windows)
python3 scripts/gen_sbom.py > SBOM.json    # regenerate the SBOM (a test fails if it is stale)
python3 scripts/smoke_e2e.py  # real socket: IPC → plan → approval → write → SQLite → trace
python3 scripts/dev_bridge_check.py   # UI ⇄ real runtime over the socket, 11 checks
cd apps/desktop && npm run verify     # typecheck + 88 UI tests + production build

# the UI against the REAL Python gate (dev only; Vite proxies /ipc to the loopback runtime)
python3 runtime/myagent/api/devserver.py --dir /tmp/aura_dev_work --http-port 5199 &
# browser pack against a local page (dev only): add --browser --allow-local-hosts
cd apps/desktop && npm run dev        # http://<host>:5180 — chip reads RUNTIME
# live voice is optional; set GEMINI_API_KEY in this Vite server's environment (never in UI/source)
# with no dev runtime up, the same page falls back to the mock and says so on the chip
```

## Gates

| Gate | State | Evidence |
|---|---|---|
| Contract generated from the v7 file | **PASS** | `agent/gen_contracts.py` → 20 typed verbs, 9 IPC ops, permission matrix |
| Policy gate, deny-by-default, one function | **PASS** | `runtime/myagent/policy/policy.py` — 64 adversarial cases, 0 bypass |
| Approval bound to payload (tamper/replay/expiry/cross-verb) | **PASS** | `tests/test_policy.py` |
| Path allow-list / traversal | **PASS** | 12 traversal cases denied; resolve-then-compare |
| Homoglyph + malformed verb names | **PASS** | 5 spoof cases denied |
| Payload budget (64 KB) + bounded schemas | **PASS** | `tests/test_policy.py` |
| Executor unreachable without a verdict | **PASS** | `tests/test_executor.py` — no file appears before approval |
| IPC: token, version, unknown fields, unknown ops, deadline | **PASS** | `tests/test_ipc.py` (7) |
| Task machine matches the contract diagram | **PASS** | `tests/test_task.py` derives from `AURA_v7_model.json` |
| Provider retry/fallback on transient failures; mapping and sanitization | **PASS (offline only)** | `tests/test_planner.py` — one bounded retry for retryable errors (429/5xx/timeout), then configured-provider fallback; permanent errors do not retry; mocked Gemini/Grok HTTP responses, no live API |
| Gemini/Grok text adapters | **PARTIAL (live untested)** | `runtime/myagent/providers/router.py` — threaded HTTP, response caps, safe errors; Grok uses `/v1/responses` + strict planner JSON schema; mocked success/failure tests pass |
| Encrypted turns at rest, FTS5, redacted replayable traces | **PASS** | `tests/test_storage.py` |
| Untrusted content cannot author R2+ action | **PASS** | `tests/test_perception.py`, `test_planner.py` |
| End-to-end over the socket | **PASS** | `scripts/smoke_e2e.py` → 6/6 |
| Rust host / authenticated IPC | **PARTIAL (CI-proven compile + pipe; window/packaged path unproven)** | GitHub Actions on `windows-latest` passes end-to-end: full Python suite including Windows named-pipe and Playwright Chromium tests, `cargo fmt --check`, PyInstaller frozen runtime, MSVC `cargo check --all-targets` and native `cargo test` (PR #25 run 50100214391). Tauri window launch/shutdown and sidecar behavior inside an installed app remain unexercised (`ADR-023`) |
| React UI (workspace shell, approval card, command center, Memory Explorer, persona and memory-context selectors) | **PARTIAL** | `apps/desktop` — 88 UI tests, including direct Tauri/Gemini WebSocket setup handshake; memory-context UI requires per-request consent and exact record selection; Tauri `invoke` provider path compiles on Windows CI, but installed-app launch/credential-store behavior remains unverified |
| Live voice (reference-inspired UI, direct Gemini) | **PARTIAL (native path compile-verified; live path untested)** | Dev: PCM client + Vite same-origin relay using server env key. Packaged path: password input → OS credential store → native one-use Gemini token with locked setup and `tools: []`; mic consent, mute/stop, transcript. Windows CI compiles/tests the Rust host; actual installed keyring access and live Gemini calls remain unverified (`ADR-022`, `ADR-024`) |
| Per-op IPC payload contract | **PASS** | `require_payload_fields` in `api/ipc.py`; unknown/missing/wrong-typed payload fields → `E_SCHEMA_INVALID` (3 new tests) |
| Real Gemini / Grok call | **NOT TESTED** | no keys by design; adapters return `E_CONFIG_MISSING` / fixtures |
| Windows verbs (UIA, capture, messaging, volume) | **IMPLEMENTED, BACKEND-GATED** | `tools/windows_uia.py`, `perception/capture.py`, `tools/messaging.py`, `tools/system.py`; tested against deterministic backends; real OS backends raise `E_TOOL_FAILED` until installed |
| Signed updates (P7) | **PASS (verifier), apply unproven** | `installer/updater.py` — Ed25519 over `version+sha256+notes_url`; every failure is `E_UPGRADE_REFUSED`; rollback point recorded before apply; 21 tests incl. the `UpdateOffer` IPC path. MSI apply is injected and defaults to refusal |
| Sandbox ceiling (P7) | **PARTIAL** | `security/sandbox.py` — wall-clock, 8-step budget, payload cap, sticky kill, `E_SANDBOX_ESCAPE`. Process-lifetime OS isolation now exists: kill-on-close Job Object in the Rust host (`sidecar/job.rs`, PR #8, CI-tested). Restricted-token/resource OS isolation is still not built and `report()` says so |
| SBOM (P7) | **PASS** | `SBOM.json` (CycloneDX 1.5 subset) scans source-only imports, prunes local build caches, and uses `requirements.lock` plus npm lock for stable versions; regeneration test passes |
| Perception boundary (P6) | **PASS (logic), backends unproven** | `perception/ocr.py` — tree beats OCR, `trust: untrusted` fixed at construction, password values scrubbed; Windows OCR / UIA-tree providers import-guarded |
| PII redaction (P6) | **PASS** | `orchestration/input_router.py` — the only redactor; numbered typed placeholders; Luhn-checked cards; scan runs on redacted text |
| Input intake (P6) | **PASS** | `IntakeFrame` wired (7 of 9 IPC ops inbound; `PlanStep`/`ActionResult` are outbound); size in bytes before redaction; bounded context buffer |
| OS event observer (P6) | **PARTIAL** | `perception/events.py` — opt-in, throttled, erasable, closed event kinds with **no key event**; the Windows foreground provider is injectable and not built |
| Browser pack — `read_page` / `fill_form` / `submit_form` (P8) | **PASS (real Playwright, local page)** | `runtime/myagent/tools/browser.py` — 20 tests in `tests/test_browser.py`; one of them drives headless Chromium (worker thread, `expect_navigation`, read-back of every filled value) against a local HTTP page and gets the confirmation `ORD-123456`; live in the UI through the real gate: page read → fill card → submit card → `ORD-778899` (`review_assets/ui_p8_three_verbs_done.png`). No backend installed → `E_TOOL_FAILED`, never a fake success |
| Browser host guard | **PASS** | loopback, RFC1918, link-local and bank/gov hosts refused with `E_SCOPE_DENIED` before any request (6 blocked + 2 allowed pinned in tests and probed in `audit.sh`); `--allow-local-hosts` exists only in the dev server and only for local demos |
| Browser safety | **PASS** | `fill_form` never submits, refuses credential-named fields and credential-shaped values (`E_POLICY_DENY`), verifies every value stuck (read-back), caps 40 fields; page text is returned as `trust: untrusted`; `submit_form` is a separate R4 step, one submit per form (`E_APPROVAL_MISMATCH`), confirmation must be printed by the page or the tool fails |
| Result verifier | **PASS (evidence-shape gate)** | `orchestration/verifier.py` checks per-verb evidence before completion; malformed success → uncertain → `E_VERIFY_FAILED`, no later steps; `open_app` stays uncertain until host observes launch (`tests/test_verifier.py` + runtime integration) |
| Health & diagnostics | **PASS (local aggregation)** | `diagnostics/health.py` separates core liveness from provider configuration; no provider → degraded notice, not safe mode; deep FTS failures are generic and do not leak exception text (`tests/test_health.py`, two `audit.sh` checks). Provider reachability is still request-time via retry/fallback, not probed at startup |
| Session & context | **PASS (bounded core + UI continuation)** | `orchestration/session.py` uses at most 50 turns and a 4096 estimated-token history budget; SQLite schema v3 persists trust provenance and memory metadata, old unknown turns migrate untrusted, UI reuses returned session id in memory; untrusted history taints new plans (`tests/test_session.py`, runtime/planner tests) |
| Memory manager + Explorer | **PASS (no automatic injection; explicit per-request context)** | `MemoryManage` CRUD requires consent for writes/edits/forget; schema v3 persists provenance and consent timestamp. The Command Center can include 1–3 exact selected records only after per-request consent; prompt marks them untrusted and Planner denies R2+ side effects. No auto-extraction/vector search (`ADR-021`, memory/IPC/planner/runtime/UI tests) |
| Persona | **PASS (bounded style selector)** | Three reviewed Bangla/English profiles; selector saves only a profile ID locally, IPC enum and runtime reject arbitrary text; no change to tools/permissions or memory flow (`ADR-020`, persona and Command Center tests) |
| SLOs measured | **NOT STARTED** | nothing to measure until the host runs |

## What is in the repository

```
contracts/                     generated: tools (14 typed verbs), ipc (9 ops), permission matrix
agent/gen_contracts.py         HTML export → contracts. idempotent; rerun after any model change
agent/resolve_io.py            P0 finding: 77% of declared io has no edge (io_proposal.json)
runtime/myagent/
  policy/policy.py             the gate: R0–R5, tokens, allow-list, schema, untrusted
  tools/executor.py            the only path to the disk; evidence, atomic writes, burst guard
  tools/apps.py                app allow-list (exe_id, never a command line)
  tools/browser.py             read_page / fill_form / submit_form over a host guard + real Playwright
  api/ipc.py                   envelope, session token, deadlines, op registry from the contract
  api/server.py                the pipe (named pipe on Windows, socket here)
  orchestration/planner.py     plan → gate → verdicts; 8-step cap; unknown verbs dropped
  orchestration/verifier.py    per-verb evidence checks; malformed success cannot complete
  orchestration/session.py     bounded encrypted-turn context; preserves trust taint
  memory/manager.py            explicit encrypted CRUD/search; no auto-extraction/injection
  diagnostics/health.py        core liveness vs provider degradation; safe, aggregate-only report
  providers/router.py          Gemini/Grok/fixture adapters, fallback, prompt building
  storage/db.py                SQLite+WAL, migrations, FTS5, sealed turns, redacted traces
  perception/untrusted.py      data/instruction boundary (labels, never rewrites)
  task.py                      11-state machine, 3 terminal, fail-closed approval expiry
  runtime.py                   the seam: UserCommand → plan → gate → approval → execute → verify
apps/desktop/src/features/voice/ reference-inspired PCM live voice UI + lifecycle hook (dev relay only)
apps/desktop/src/lib/live-relay.server.ts server-only Gemini Live relay (key from env)
apps/desktop/live-vite-plugin.ts dev WebSocket upgrade, origin guard and one-session cap
apps/desktop/src-tauri/        Tauri v2 host IPC/token handoff + sidecar supervisor; native build still unverified
.github/workflows/windows-p1.yml Windows MSVC compile + named-pipe smoke + UI verification; green on GitHub Actions (runs 49742456796 on the PR, 49743207915 on main, 2026-12-16)
docs/adr/                      24 ADRs, each pointing at the code and test that implements it
docs/threat-model.md           STRIDE over 9 trust zones, marked ✅ / 🟡 / ⬜ honestly
tests/                         218 tests in 18 files; Windows named-pipe smoke test is runner-only
```

## Next three sessions (in this order, because the gates depend on it)

1. **P1 close-out — Windows host/runtime E2E.** The Rust host now initializes the authenticated
   RuntimeClient, starts/restarts/reaps the sidecar, and the Python server has a current-user ACL
   named-pipe listener plus a shared host token. Proven on GitHub Actions `windows-latest`
   (2026-12-16, runs 49742456796 / 49743207915): native MSVC compile + native Rust tests, the
   full Python suite with the named-pipe round-trip, and the frozen `aura-runtime.exe` build.
   Still unproven: Tauri window launch/shutdown and the packaged sidecar path inside an
   installed app — these need a real Windows desktop run.
2. **The Windows half — closed through PR #13, and what remains.** Closed: the foreground-window
   observer backend (`windows_foreground`, real user32) and the kill-on-close Job Object
   (`sidecar/job.rs`) are CI-tested; the OCR/UIA guard refusals *and the real backends* now run
   on the real runner — a live pywinauto click that changes a real window
   (`tests/test_windows_uia_real.py`) and Windows.Media.Ocr reading a generated PNG through
   `ContextExtractor` (PR #13); msiexec apply is built and the freshly built MSI installs and
   uninstalls silently on that runner (PR #10); release checklist/SLOs/advisory review/rollback
   live in `RELEASE.md` with an optional signtool step (PR #15). Still open: real signing
   secrets (needs a CA certificate), shipping the OCR/UIA providers inside the frozen runtime,
   a real audio device for pycaw, and the Tauri window itself.
3. **Voice + core orchestration validation.** Selected memory context is now a per-request opt-in
   in the UI and is tagged untrusted at the Planner. The reference-style live voice path is present
   in the development UI, but needs a configured server key for a real call and a packaged relay
   for Tauri. Other unbuilt pieces include `voice/stt.py`, `diagnostics/{audit,telemetry}.py`, and
   provider adapters. No declared-only executable verb
   remains; `run_shell` is prohibited by the contract and stays absent by design.

## The bridge (UI ⇄ runtime) — what actually crosses the boundary

```
webview (src/lib/ipc.ts)
  └─ validate(op, payload)            ← same rules as the contract, before sending
     ├─ Tauri: invoke('ipc_call') → bridge.rs (rebuilds envelope, own token) → pipe/socket
     └─ dev:   POST /ipc  → Vite proxy → devserver.py --http-port (loopback only) → Bridge
                                          └─ require_payload_fields → token → handler → deadline
                                             └─ Runtime → Planner → PolicyEngine → Executor
```

Proof on the real socket (`python3 scripts/dev_bridge_check.py`, 11/11): health, wrong token
refused, plan → approval → executed, the file on disk holds the approved bytes, approval is
single-use, a `run_shell` plan is cancelled with `E_POLICY_DENY` and **no approval is offered**,
untrusted content cannot author a side effect, an unknown payload field is rejected.

Two real defects this wiring exposed, both fixed at the boundary:
- **`expires_at` unit mismatch** — the Python runtime mints epoch **seconds**, the card read
  milliseconds → every real approval showed "মেয়াদ শেষ" on arrival. Normalised in `expiresAtMs`,
  covered by a test with both units.
- **payload fields were unchecked** — the envelope schema was enforced, the *payload* was not, so
  `{"text":"x","lang":"bn","sudo":true}` reached the handler. Now rejected with `E_SCHEMA_INVALID`.

`devserver.py --http-port` exposes the session token on loopback `GET /session-token`. That is a
dev convenience and a deliberate hole: it never binds `0.0.0.0`, never runs without the flag, and
the UI's dev transport returns `null` when `import.meta.env.DEV` is false.

## Desktop UI (P1) — what exists, and what it is running on

```
apps/desktop/src
  lib/ipc.ts                     one transport interface; envelope built + validated before send
  lib/mock.ts                    in-browser runtime that enforces the same rules (deny R5,
                                 approval for R2–R4, single-use, expiry, untrusted refuses)
  features/approval/ApprovalCard exact args table + risk class + plain-Bangla consequence
                                 + countdown; destructive classes need an explicit tick
  features/command-center/       goal input, plan timeline with ALLOW/CONFIRM/DENY per step,
                                 evidence panel after a decision
  App.tsx                        status chip, safe mode (E_RUNTIME_DOWN), health sidebar
```

Screens rendered from the real code (Playwright, 1400 px + 420 px):
`review_assets/ui_1_home.png` … `ui_8_mobile.png`; against the **real runtime**:
`ui_real_1_approval.png`, `ui_real_2_done.png`, `ui_real_3_reject.png`; the P5 verb classes:
`ui_p5_click_approval.png` (click_element card, by accessible name) and
`ui_p5_click_failed_loudly.png` (approved, then E_TOOL_FAILED because no UIA backend is installed
— the honest state on a machine without Windows); the P7 update card:
`ui_p7_update_refused.png` (unknown key → E_UPGRADE_REFUSED) and
`ui_p7_update_verified.png` (real Ed25519 offer signed by `scripts/sign_update.py`, verified in the
browser through the runtime, and *not* installed — this build has no apply backend); the P6 HUD:
`ui_p6_hud_intake.png` (scope, pause, and an `IntakeFrame` round trip showing 2 PII redactions
and 2 injection flags from the real router); `ui_memory_explorer.png` (real runtime: explicit save, provenance shown; Playwright then edits and forgets the row, console errors 0).

Honest boundary: the screenshots marked `ui_real_*.png` are driven by the **real** runtime
(fixture provider, real PolicyEngine + Executor, real file on disk, real sha256 in the evidence
panel). The `ui_1..8` set is the mock fallback. The Tauri window and the Windows named pipe are
not exercised here — the Rust host parses but is not compiled in this sandbox.

- **v7.9.0 — ল্যাপটপ-পরীক্ষার প্রতিটি ব্যর্থতার মূল কারণ (2026-12-20):** স্ক্রিনশটের অভিযোগ থেকে
  গভীর বিশ্লেষণ — (১) **ত্রুটির কারণ এখন দৃশ্যমান**: 🔧 লাইনে আর শুধু কোড নয়, পুরো কারণ লেখা আসে;
  (২) **ফ্রজেন রানটাইম শক্তিশালী**: PyInstaller এখন mss/Pillow/imageio-ffmpeg/comtypes/pycaw/certifi
  সহ বাঁধে, selftest সব মডিউল exe-র ভেতরে আমদানি হয় কিনা যাচাই করে (আগে শুধু ২টি দেখত);
  (৩) **netsh-পার্সার যেকোনো উইন্ডোজ-ভাষায়** কাজ করে (বাংলা লোকেলে "সিগন্যাল/স্টেট" বোঝে);
  (৪) **"হাই/কেমন আছো/ধন্যবাদ"** এখন সার্ভার ছাড়াই মুহূর্তে উত্তর দেয় (E_TIMEOUT-এর সমাধান);
  (৫) **"chrome খোলো"** এখন মডেল ছাড়াই লোকালি চলে; (৬) নতুন **system_doctor** — "ডায়াগনস্টিক চালাও"
  বললে কোন অংশ জীবিত, কোনটা এবং কেন ভাঙা, সব নাম ধরে বলে (R0); (৭) নতুন **recall_memory** —
  ভয়েসে "আমার মাম কে?" হলে সংরক্ষিত স্মৃতি খুঁজে দেখে, না পেলে সত্যি বলে (ভয়েস সেট ১৬→১৮);
  (৮) রানটাইমের মেমরি-ম্যানেজার কার্যকরী পথে যুক্ত (লাইভে "মনে রাখো" ভাঙা ছিল);
  (৯) **ChatGPT/Gemini-স্টাইল কথোপকথন-ট্যাব** — নতুন ট্যাব (+), প্রতিটি ট্যাব নিজের কথোপকথন ও
  ইঞ্জিন-সেশন মনে রাখে, বন্ধ করে খোললেও থাকে, স্বয়ংক্রিয় শিরোনাম; (১০) চ্যাট-সারফেসে ট্যাব-বার ও
  নতুন CSS। Gates: pytest **351** · vitest **133** · audit.sh **90/0/1** · typecheck · build ·
  smoke_e2e · dev-bridge 11/11। পরবর্তী ধাপ: ল্যাপটপে নতুন MSI-র স্ক্রিনশট-প্রমাণ নিয়ে FINAL_RELEASE_REPORT.md।

- **v7.9.0 রিলিজ (২০ ডিসেম্বর ২০২৬):** MSI **AURA-Windows-MSI 83,547,402 B** (run 50579992485)
  — ফ্রজেন সেলফটেস্ট ১০/১০ রানটাইম-মডিউল exe-র ভেতরে আমদানিহয় (mss/Pillow/imageio-ffmpeg/
  comtypes/pycaw/certifi সহ); Windows CI run 50578301264 success। CI-fix PR #43–#45: ফ্রজেন-
  সেলফটেস্ট ডায়াগনস্টিক (`::error::` অ্যানোটেশন) ও comtypes-ওয়ার্ম-আপ বাদ (প্রমাণ: বাদেও ১০/১০ পাস)।
  **চূড়ান্ত রিপোর্ট: FINAL_RELEASE_REPORT.md** — ল্যাপটপ-পরীক্ষার অপেক্ষায় §৩-এর ৮টি ধাপ।

## Limits of this environment (so nothing is oversold)

- No Windows, no WebView2: the Tauri window cannot be run here. The React UI *is* runnable and
  screenshotted — in a browser, on the mock transport (see the section above).
- The Rust host parses but is not compiled (no `tauri` crate available offline; crates.io reachable,
  but a Tauri 2 build needs the Windows toolchain for a Windows target).
- No API keys: real model calls are unverified by design; fixtures prove the pipeline.
- Bengali STT quality: not measured.


## v7.9.1 local source repair addendum — 2026-12-20

This addendum records changes made directly to the latest uploaded source tree during the current repair session. It supersedes older OPEN rows only where explicitly stated; it does not claim a new Windows release.

- Weather: added a persistent default location preference (`Khulna, Bangladesh`) shared by Tauri and Python via `AURA_HOME/preferences.json`; Settings can read and save it; explicitly supplied weather locations still take precedence. Weather parser rejects missing/non-finite core values instead of inventing zeroes.
- Language: Home Chat, Voice Panel, and Command Center now send `bn` for Bengali/mixed script and `en` for English text.
- Voice action path: direct Live API tool calls remain restricted to curated R0/R1 operations. When the user explicitly reviews a transcript and presses “কমান্ড হিসেবে পাঠান”, that exact text enters normal `UserCommand` as user-confirmed intent; R2+ actions still pause at the separate approval card. This fixes a prior mismatch where even reviewed transcripts were tagged untrusted and could not request approval.
- Settings: provider key status checks are independent; a failure for one provider no longer hides the other provider's status.
- UI: improved message/body font sizes, composer controls, dashboard content sizes, and desktop chat rail width; tablet/mobile layouts collapse responsively.
- Robustness: conversation localStorage is validated and bounded before rendering; malformed records are discarded rather than crashing the dashboard.
- Browser tests: if Playwright is present but its Chromium binary is absent, the real-browser test now reports SKIP with the missing prerequisite rather than a misleading failure.

### Local verification evidence

- `python -m compileall -q runtime scripts installer`: PASS.
- `bash audit.sh`: 88 PASS, 0 FAIL, 3 SKIP (desktop npm checks and Python suite are deliberately outside this static audit).
- All 35 Python test files were executed in grouped runs: 354 PASS, 9 SKIP (one missing Chromium binary and eight Windows/pywinauto prerequisites), 0 FAIL. `smoke_e2e.py`: 6/6 PASS.
- `tsc --noEmit` is blocked by unavailable `@types/node` and `vite/client`; a syntax-only TypeScript transpilation pass covered 43 `.ts/.tsx` files with no syntax diagnostics.
- `npm ci`: BLOCKED by npm registry DNS/network error (`EAI_AGAIN`); therefore React/Vitest/typecheck/build are NOT TESTED here.
- Rust/Tauri: NOT TESTED here because `rustc`/`cargo` are absent.
- Windows 11 app, WebView2, microphone, Wi-Fi, screen recording and installer acceptance remain to be performed on a real Windows machine.

No MSI/EXE release is claimed by this local repair.
