# AURA v7 — নতুন চ্যাট হ্যান্ডঅফ (সেশন ৫, ২০১৬-১২-১৬)

## এই সেশনে যা হলো (তিনটি কাজ + MSI + রিপোর্ট)

তিনটি queued কাজ এক সাইকেলে শেষ, দুটো PR merge, সব CI সবুজ, নতুন MSI তৈরি:

1. **P1 — sidecar restart test (PR #8):** `apps/desktop/src-tauri/src/sidecar.rs`-এ প্রথম test module। `#[cfg(test)] spawn_override` hook দিয়ে আসল runtime ছাড়াই state machine পরীক্ষা: live child restart হয় না; kill → backoff-সহ restart (0.5s/1s/2s) → MAX_RESTARTS=3-এ sticky SafeMode; failed respawn-এ `Restarting(n)` দেখা যায়; প্রথম backoff ঘড়িতে মাপা। ৪টি Rust test।
2. **P1/P7 — Job Object (PR #8):** নতুন `apps/desktop/src-tauri/src/sidecar/job.rs` — kill-on-close Windows Job Object (kernel32 FFI সরাসরি, নতুন crate নেই)। crash হলেও Python child orphan হয় না। SDK struct layout compile-time assert (64/48/144; windows-rs/Go/x/sys থেকে মিলিয়ে সঠিক করা) + CI test যে job drop করলে child মরে। **গুরুত্বপূর্ণ পাঠ:** `mod job;` sidecar.rs-তে থাকলে file যায় `src/sidecar/job.rs` — `src/job.rs` নয় (E0583, একবার CI red হয়েছিল)।
3. **P4 — Memory export (PR #8):** `MemoryExplorer.tsx`-এ “রপ্তানি (JSON)” button — client-side, versioned payload (`aura-memory-export`, v1), schema-এ নতুন IPC action নেই। +২ test → **UI 68/68**।
4. **Windows-half verification (PR #8):** `runtime/myagent/perception/events.py`-এ real `windows_foreground()` (user32; headless-এ None; কখনো raise করে না) + `tests/test_windows_half.py` — guard refusal সব OS-এ, real OS call (foreground/observer/pywinauto import-guard) শুধু `os.name=="nt"`-এ (CI Windows runner-এ চলে)। ৫টি Rust test (৪ sidecar + ১ job) Windows CI-তে pass।
5. **Docs (PR #9):** STATUS.md + roadmap-এ PR #8 evidence (runs 49803763922/49804869808/49808959190, 68/68); `sandbox.py` report-এর `os_isolation` এখন “kill-on-close Job Object in Rust host; restricted-token not built” (পুরনো “not built” মিথ্যা হয়ে যেত)।

## CI/টুল নোট (পুনরায় কাজে লাগবে)

- **wasm rustfmt:** `npm i @scalar/rust-fmt` → `await format(src, { edition: '2021' })` — cargo fmt-এর সাথে মিলে (সব পুরনো .rs clean ছিল)। Linux-এ cargo নেই, এটাই local formatter।
- **windows-p1.yml:** compile/test step-এ failure-এ cargo tail একটা multiline `::error` annotation হিসেবে যায় (log fetch blocked হওয়ায়) — সেটা রাখা আছে, দরকার হলে কাজে লাগবে; exit code preserve করে, check দুর্বল হয় না।
- Node/npm: `apps/desktop`-এ `npm ci` দরকার (session reset-এ node_modules মুছে যায়); Python: `/tmp/aura-venv` recreate (`python3 -m venv /tmp/aura-venv && pip install -r requirements-dev.txt`)।
- সবুজ CI run: PR#8 `49803763922`, main p1 `49804869808`, PR#9 `49808007431`, main p1 `49808959202`, **MSI `49808959190`** (artifact `AURA-Windows-MSI`, ১৪ দিন)।
- Known local-only failure: `test_real_playwright...` (sandbox-এ CDN blocked; CI-তে সবুজ — দুর্বল করবেন না)।

## বাকি কাজ (roadmap অনুযায়ী, ক্রম বদ্ধতম)

1. **P2 live smoke:** user নিজে repo secret `GEMINI_API_KEY` রাখবেন + Actions → gemini-smoke.yml → Run workflow (workflow_dispatch only)। তার আগে P2 PARTIAL থাকবে।
2. **P1/P4 installed-UI manual gate:** ইনস্টল করা app-এ clean shutdown, child kill/restart পর্যবেক্ষণ; Memory export/forget manual smoke।
3. **P5/P6 real backends:** pywinauto UIA, Windows OCR/capture provider (CI-তে install করে বা user PC-তে), adversarial approval runner।
4. **P7 বাকি:** MSI apply/rollback (msiexec), Authenticode, restricted-token/resource isolation, advisories, release checklist।

## ব্যবহারকারীকে যা বলা হয়েছে

নতুন MSI (`49808959190`) ইনস্টল করতে; চাইলে secret + Run workflow (P2 live)। সহজ বাংলায়, কোনো key কথা হয়নি।
