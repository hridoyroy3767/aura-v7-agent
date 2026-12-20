# AURA v7 — সম্পন্ন-কাজের সোর্স (আপডেট: ২০২৬-১২-১৬)

> এই ফাইলটি এখন পর্যন্ত সব কাজের **একক উৎস (single source of truth)**।
> main @ `914b190` (PR #17 merge) · PR #1–#17 merged · প্রতিটি দাবির CI/test প্রমাণ আছে।

## ১. স্ন্যাপশট (সংখ্যায়)

| বিষয় | অবস্থা |
|---|---|
| Python test suite | **২৩৫ collected** (২০ ফাইল; Windows-only লিনাক্সে skip, CI-তে চলে) |
| Desktop UI test | **74/74** + typecheck + production build ✓ |
| Updater test | **26/26** (msiexec apply, rollback, 1603 refusal সহ) |
| CI | windows-p1 (MSVC + full suite + native Rust + frozen exe self-test) ও windows-installer (build → sign-skip → **silent install/uninstall e2e** → upload) — প্রতিটা merge-এ সবুজ |
| Frozen runtime | `aura-runtime.exe` নিজে যাচাই করে ভেতরে `pywinauto`+`winsdk` আছে (`AURA_SELFTEST=1`) |
| Dependency advisory | `requirements.lock`-এর **৪টি pin = ০ known vulnerability** (PyPI/OSV feed) |
| Secret hygiene | Workflow-এ একমাত্র secret `GEMINI_API_KEY` (user-run smoke); কোডে/টেস্টে কোনো key নেই |
| সর্বশেষ MSI artifact | run `49926892582` (dashboard + সব provider-সহ frozen runtime) |

## ২. PR তালিকা — যা যা করা হলো

| PR | কাজ | প্রমাণ |
|---|---|---|
| #1–#2 | Windows provider/browser test fix + STATUS-এ CI evidence | CI সবুজ |
| #3 | Gemini live smoke harness: fail-closed secret gate (key ছাড়া কোনো request নয়, exit 0/1/2), workflow_dispatch-only | ৪ offline test; CI `49769992021` |
| #4–#5 | Voice error-path: প্রতিটি failure-এ machine-readable `reason` (৮টা category), payload-ছাড়া diagnostics | +৯ UI test; CI `49773819312` |
| #6–#7 | Transcript correction + visible mic state (মিউটে "মাক বন্ধ" chip) | CI `49784546887` |
| #8–#9 | Sidecar lifecycle tests (restart/backoff/SafeMode), **Kill-on-close Job Object** (crash-এও orphan নয়), **Memory Explorer JSON export**, real `windows_foreground()` + Windows-half guards | CI `49803763922`; desktop 68/68 |
| #10–#11 | **প্রফেশনাল ড্যাশবোর্ড** (KPI tile, স্মৃতি-বিন্যাস bar, live যাচাই, Bengali অঙ্ক, সৎ failure state), **msiexec apply backend** (`/qn /norestart /l*v`, non-zero → rollback intact), **আসল silent install/uninstall e2e** runner-এ | UI 74/74, updater 26/26; MSI run `49827108153` (exit 0/0) |
| #12 | নতুন-চ্যাট handoff doc (সেশন ৬) | docs |
| #13 | **P5/P6 আসল Windows backend**: runner-ে সত্যি WinForms window-এ `Uia.click` (label বদলায় = প্রভাব প্রমাণিত), `WindowsOcrBackend` দিয়ে আঁকা PNG পড়া + `ContextExtractor` e2e | PR `49837087031`, main `49838218014` |
| #14 | (docs PR — বন্ধ, merge হয়নি; পরে #15/#16-এ পুনর্স্থাপিত) | — |
| #15 | **P7 release hardening**: `RELEASE.md` (checklist, SLO টেবিল, advisory review, rollback, GHSA steps), **optional signtool signing step** (secret ছাড়া skip — কখনো নকল pass নয়), workflow-edit CI trigger gap fix | PR `49909625115`, main `49911690993` |
| #16 | **Phase B**: `pywinauto`+`winsdk` lock-এ pin (win32 marker), PyInstaller `--collect-all winsdk`, **frozen exe self-test** (ভেতর থেকে import প্রমাণ) উভয় workflow-এ; gen_sbom marker-strip | PR `49919457114`, main `49922030462`/`49922030393` |
| #17 | **লুকানো CI বাগ ধরা**: সবুজ run-েও ২টা failure annotation লুকানো ছিল — (ক) dashboard test element-existence দিয়ে race করত (এখন verdict-এ অপেক্ষা), (খ) pwsh শুধু শেষ command-এর exit দেয় → fail থাকেও build সবুজ! এখন `shell: bash (-e)` | PR `49924986441`, main `49926892162` — ০ failure annotation |

## ৩. AURA এখন যা করতে পারে

**✅ প্রমাণিত (CI/test):**
1. **ড্যাশবোর্ড** — live runtime/provider/policy health, মোট ও ধরনভিত্তিক স্মৃতি, যাচাই তালিকা, রিফ্রেশ; ব্যর্থতা সবুজ শূন্য না দেখিয়ে সৎভাবে "নেই"/"লোড ব্যর্থ" দেখায়
2. **স্মৃতি** — remember/edit/forget(consent)/list/search(FTS)/export; planner per-request opt-in নির্বাচন
3. **নীতি ও approval** — destructive/external কাজ বিনা অনুমোদে deny; approve করলে scope+session MAC-বাঁধা, একবারই ব্যবহারযোগ্য; expired/replay/mismatch আক্রমণের adversarial test
4. **Windows UIA** — নাম দিয়ে window/বাটন/ফিল্ড খোঁজ, click, set/get text (আসল pywinauto, runner-ে প্রমাণিত)
5. **Windows OCR** — screenshot থেকে লেখা (Windows.Media.Ocr), extractor e2e; সংবেদনশীল pattern redaction
6. **ফাইল** — read (sha256+size), write/create, trash (burst-limited, restorable)
7. **ব্রাউজার** — open/type/click/read automation (local tests)
8. **মেসেজিং** — channel/target-সহ draft send, digest+persistence, provider id ফেরত (approval লাগে)
9. **ইনস্টল/আপডেট** — MSI silent install/uninstall (runner-ে exit 0/0), msiexec apply, ভুল ভার্সনে স্বয়ংক্রিয় rollback; app বন্ধেও orphan প্রসেস নয়
10. **নিরাপত্তা কাঠামো** — PII redaction, untrusted tagging, named-pipe ACL + host token, SBOM freshness, advisory review (০ vuln), release checklist/SLO/GHSA procedure

**🟡 প্রস্তুত, চালু করতে আপনার একটা কিছু লাগবে:**
- **জীবন্ত LLM কল** — secret `GEMINI_API_KEY` + Actions → Gemini smoke → Run workflow
- **Signed release** — `RELEASE_SIGNING_CERT`/`RELEASE_SIGNING_PASSWORD` থাকলে sign step নিজে চালু
- **ভলিউম নিয়ন্ত্রণ** — লজিক আছে, runner-এ audio device নেই
- **ভয়েস** — UI+wiring+error instrumentation আছে; লাইভ call-এ key+relay লাগবে

**⬜ এখনো নেই:** `voice/stt.py`, Tauri window-এর CI e2e, restricted-token isolation, version-rollback e2e (দুই ভার্সনের MSI), Dependabot alerts (repo setting — আমার token দিয়ে চালু হয় না)

## ৪. Architecture এক নজরে

```
Tauri Desktop UI (React: dashboard/memory/approval/screen/voice/command-center)
        │ IPC (Rust bridge + transport)
Rust Host: RuntimeClient auth · sidecar lifecycle · kill-on-close Job Object · named pipe (ACL+token)
        │
Python Runtime (runtime/myagent): api(server/ipc) · orchestration(planner/session/verifier)
  · policy(approval MAC) · providers(Gemini/Grok router) · perception(capture/OCR/redaction)
  · memory(store/FTS/export) · tools(UIA/files/browser/apps/messaging/system) · security(sandbox)
        │
Windows: real UIA windows · Windows.Media.Ocr · msiexec MSI · browser · provider APIs
```
বিস্তারিত: `STATUS.md`, `AURA-v7-Completion-Roadmap-BN.md` (P0–P7 gate table), `RELEASE.md` (release ops), `AURA-New-Chat-Handoff-BN.md` (সেশন-৬ handoff)।

## ৫. চাবি-কাঠামোর ফাইল

| পথ | কাজ |
|---|---|
| `runtime/myagent/policy/policy.py` | Approval engine + MAC minter |
| `runtime/myagent/tools/windows_uia.py` | আসল UIA backend (pywinauto) |
| `runtime/myagent/perception/ocr.py` | `WindowsOcrBackend` (winsdk) + extractor |
| `installer/updater.py` | msiexec apply + rollback |
| `apps/desktop/src/features/dashboard/` | ড্যাশবোর্ড (UI 74/74) |
| `runtime/packaged_entry.py` | Frozen exe entry + `AURA_SELFTEST` |
| `requirements.lock` | ৪ pin (২ Windows-provider marker-সহ) |
| `.github/workflows/windows-p1.yml` | MSVC+full suite+self-test (fail-fast bash) |
| `.github/workflows/windows-installer.yml` | build → sign(skip) → e2e install/uninstall → upload |
| `RELEASE.md` | checklist, SLO, advisory, rollback, GHSA |

## ৬. বাকি কাজ

**আপনার পাশে (একবার করে):**
1. সর্বশেষ MSI ইনস্টল + একটা memory export পরীক্ষা — run `49926892582` (artifact `AURA-Windows-MSI`)
2. *Settings → Code security* থেকে **Dependabot alerts** চালু
3. চাইলে secret `GEMINI_API_KEY` + Gemini smoke Run (optional)
4. চাইলে signing cert দিলে signed release স্বয়ংক্রিয়
5. Installed-app acceptance: clean shutdown + export/forget একবার

**আমার পাশে (পরবর্তী engineering):** version-rollback e2e (দুই ভার্সনের MSI), restricted-token OS isolation, Tauri window e2e, pycaw (device পাওয়া গেলে), voice STT/relay packaging।
