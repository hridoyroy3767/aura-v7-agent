# AURA v7 — নতুন চ্যাট হ্যান্ডঅফ (সেশন ৬, ২০২৬-১২-১৬)

## এই সেশনে যা হলো (বাকি ৩০% ধাপে ধাপে + প্রফেশনাল ড্যাশবোর্ড)

PR #10 (code) ও PR #11 (docs) — দুটো merge, সব CI সবুজ:

1. **প্রফেশনাল ড্যাশবোর্ড** — `apps/desktop/src/features/dashboard/` (Dashboard.tsx + dashboard.css + test): চারটি KPI tile (রানটাইম অবস্থা, AI প্রোভাইডার, স্মৃতি মোট, নীতি ইঞ্জিন), স্মৃতি-বিন্যাস stacked bar + legend, live যাচাই তালিকা (স্টোর/পলিসি/সার্চ/প্রোভাইডার), সর্বশেষ যাচাই সময়, রিফ্রেশ বাটন, MOCK চিপ। **সততার নিয়ম:** শুধু শেষ HealthProbe(deep) + MemoryManage list যা বলেছে তাই দেখায় — probe ফেললে "নেই"+alert, memory load ফেললে "লোড ব্যর্থ" (কখনো সবুজ ০ নয়)। Bengali অঙ্ক (`bn()` helper)। নতুন IPC নেই। +৬ test → **UI 74/74**।
2. **P7 — msiexec apply backend** — `installer/updater.py`: `msiexec_command()` (সঠিক argv: `/i /qn /norestart /l*v log`) ও `msiexec_apply()` (injected `run` runner; non-zero exit, 1603 সহ, → `E_UPGRADE_REFused` এবং rollback point ডিস্কে অক্ষত — test-এ প্রমাণিত; Linux-এ run ছাড়া refuse)। +৫ test → **updater 26/26**।
3. **P7 — আসল e2e** — `windows-installer.yml`-এ নতুন step: ঠিক যে MSI বানানো হয়েছে সেটি সত্যিকারের Windows runner-এ `msiexec /qn` দিয়ে **install ও uninstall** হয় (exit 0/0 প্রমাণিত, ব্যর্থ হলে msiexec log tail `::error` annotation-ে আসে)। Upload এর আগে — লাল হলে artifact যায় না।

## CI/টুল নোট

- সবুজ runs: PR#10 p1 `49826048115`; main p1 `49827108132`; **main MSI `49827108153` (dashboard-সহ, e2e verified)**; PR#11 docs `49829495880`; docs-only merge-এ CI ট্রিগার হয় না (root .md path filter বাইরে)।
- windows-p1 ও windows-installer দুটোতেই এখন failure-এ cargo/msiexec error annotation যায় — raw log blocked হলেও diagnosis API থেকে পড়া যায় (`gh api .../check-runs/<id>/annotations`)।
- wasm rustfmt: `@scalar/rust-fmt` (`format(src, {edition:'2021'})`) — local-এ cargo ছাড়া fmt মিলিয়ে নিতে পারে।
- `mod job;` sidecar.rs-তে থাকলে path = `src/sidecar/job.rs` (E0583 একবার লাগিয়েছে)।
- Environment: `apps/desktop`-এ `npm ci`; Python `/tmp/aura-venv` (`requirements-dev.txt`)। jest-dom matcher নেই — plain `textContent/toContain` ব্যবহার করতে হয়।

## বাকি ৩০% (roadmap ক্রম)

1. **P5/P6 আসল Windows backend** — pywinauto UIA, Windows OCR/capture provider; CI runner-এ install করে বা user PC-তে। (Adversarial approval unit tests ইতিমধ্যে আছে: expired/replay/mismatch — `test_policy.py`, `test_browser.py`।)
2. **P7 বাকি** — signed release/update (version-rollback e2e), restricted-token/resource isolation, dependency advisories, SLO, release checklist।
3. **P2 live smoke** — user-এর কাজ: secret `GEMINI_API_KEY` + Actions → Gemini live smoke → Run workflow। আগে P2 PARTIAL।
4. **P1/P4 manual** — installed app-এ clean shutdown ও memory export/forget acceptance একবার করে।

## ব্যবহারকারীকে বলা হয়েছে

নতুন MSI `49827108153` (ড্যাশবোর্ড সহ) ইনস্টল; P2 চাইলে secret+Run; সহজ বাংলা, কোনো key নয়।
