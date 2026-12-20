# AURA v7.9.1 — Local Source Repair & Audit Report

তারিখ: ২০ ডিসেম্বর ২০২৬  
ভিত্তি: এই কথোপকথনে আপলোড করা সর্বশেষ `aura-v7-agent-main source code.zip`  
ধরন: Source-level repair; Windows release certification নয়।

## ১. সারাংশ

সোর্স কোডের React/Tauri/Python architecture, contract, tool policy, browser, memory, screen, voice এবং Settings অংশ পর্যবেক্ষণ করে নিচের নতুন ত্রুটি ও অসম্পূর্ণ সংযোগ পাওয়া গেছে। মেরামত করা সোর্সে পরিবর্তনগুলো সরাসরি যুক্ত করা হয়েছে এবং যেখানে সম্ভব regression test যোগ করা হয়েছে।

## ২. পাওয়া সমস্যা ও পরিবর্তন

### A. Weather-এর ডিফল্ট লোকেশন সংরক্ষণের বাস্তব ব্যবস্থা ছিল না

- Settings-এ লোকেশন পরিবর্তন/সংরক্ষণের UI যুক্ত করা হয়েছে।
- Tauri host-এ `get_default_location` এবং `set_default_location` command যোগ করা হয়েছে।
- `AURA_HOME/preferences.json`-এ preference রাখা হয়; একই ফাইল Python runtime পড়ে।
- ডিফল্ট লোকেশন `Khulna, Bangladesh`; request-এ নির্দিষ্ট শহর থাকলে সেটিই ব্যবহার হয়।
- Weather response-এর প্রয়োজনীয় temperature/humidity/wind/description অনুপস্থিত বা malformed হলে কল্পিত zero-value দেখানোর বদলে error দেয়।
- Python tests, Settings UI test এবং Rust unit tests যোগ করা হয়েছে। Rust tests এই পরিবেশে compile/run করা যায়নি।

### B. Chat/Voice/Command Center সব নির্দেশকে বাংলা বলে পাঠাত

- একটি shared `lib/language.ts` detector তৈরি হয়েছে।
- Home Chat, Voice Panel এবং Command Center একই detector ব্যবহার করে।
- বাংলা বা বাংলা-ইংরেজি মিশ্র লেখা `bn`; শুধু ইংরেজি লেখা `en` হিসেবে পাঠায়।
- Language utility এবং Voice typed-command test যোগ করা হয়েছে। Vitest locally run হয়নি।

### C. Voice transcript থেকে ঝুঁকিপূর্ণ কাজ approval card পেত না

- Voice transcript-এ “কমান্ড হিসেবে পাঠান” চাপলে exact দৃশ্যমান text user-confirmed `UserCommand` হিসেবে পাঠানো হয়।
- R2+ কাজের আলাদা ApprovalCard বাধ্যতামূলকই থাকে।
- সরাসরি Live API model tool-call path এখনো untrusted এবং curated R0/R1 allow-list-এ সীমিত; এটিকে unrestricted PC access করা হয়নি।
- Approval flow-এর regression assertion যোগ হয়েছে; Vitest dependency না থাকায় locally run হয়নি।

### D. একটি Provider status ব্যর্থ হলে দুটির status-ই হারিয়ে যেত

- Settings-এর `Promise.all` বদলে `Promise.allSettled` করা হয়েছে।
- Gemini বা Grok-এর একটি lookup ব্যর্থ হলেও অন্যটির অবস্থা দেখাবে; failed provider-কে “অজানা” দেখায় এবং partial error দেখায়।
- Regression test যোগ করা হয়েছে; Vitest locally run হয়নি।

### E. UI readability এবং layout

- Home Chat message, input, voice transcript, notes এবং primary dashboard content-এর font size/line-height বাড়ানো হয়েছে।
- Desktop-এ chat rail আরও ব্যবহারযোগ্য width পায়; tablet/mobile breakpoint-এ chat/voice অংশ নিচে collapse হয়।
- Settings location input-এর focus/disabled state style যোগ করা হয়েছে।
- `localStorage`-এ corrupt/old conversation data থাকলে render crash না করে invalid item discard করার bounded validation যোগ করা হয়েছে।
- Browser-rendered screenshot তৈরি/পরীক্ষা সম্ভব হয়নি, তাই UI visual approval এখনো pending।

### F. Browser test reliability

- Playwright installed কিন্তু Chromium browser binary না থাকলে browser E2E-কে স্পষ্ট prerequisite message সহ SKIP দেখানো হয়; binary অনুপস্থিতিকে product bug হিসেবে FAIL দেখায় না।

## ৩. স্থানীয় পরীক্ষার ফলাফল

| পরীক্ষা | ফলাফল | ব্যাখ্যা |
|---|---:|---|
| Python test files — ৩৫টি ফাইলে group run | ৩৫৪ PASS, ৯ SKIP, ০ FAIL | ১টি Chromium E2E ও ৮টি Windows-only / pywinauto test এই Linux environment-এ skip |
| `python -m compileall -q runtime scripts installer` | PASS | Python source compile |
| `bash audit.sh` | ৮৮ PASS, ০ FAIL, ৩ SKIP | Static contract/security/UI gate; npm tests ও Python suite আলাদা run |
| `python scripts/smoke_e2e.py` | ৬/৬ PASS | IPC → planner → approval → executor → evidence → auth refusal |
| TypeScript/TSX syntax transpilation | ৪৩টি ফাইল PASS | Global TypeScript transpile; syntax diagnostics নেই, full typecheck নয় |
| `npm ci` | BLOCKED | npm registry DNS/network `EAI_AGAIN`; dependencies পাওয়া যায়নি |
| `tsc --noEmit` | NOT PASS / BLOCKED | `@types/node` এবং `vite/client` অনুপস্থিত; এটি source type error হিসেবে গণ্য করা হয়নি |
| Rust/Tauri build | NOT TESTED | এই environment-এ `rustc` ও `cargo` নেই |
| Windows 11 / MSI / WebView2 / real microphone | NOT TESTED | বাস্তব Windows laptop প্রয়োজন |

গুরুত্বপূর্ণ: Python pytest suite সবগুলো module ভাগ করে চালানো হয়েছে। একবারে পুরো suite চালালে command timeout-এর মধ্যে process exit করেনি; তাই সেটিকে একক full-suite run হিসেবে PASS দাবি করা হচ্ছে না। Grouped executions-এ মোট ৩৫৪ PASS, ৯ SKIP, ০ FAIL পাওয়া গেছে।

## ৪. এখনো বাকি এবং কেন

1. **React/Vitest/typecheck/build:** npm dependencies install করতে হবে; এই সেশনে registry DNS ব্যর্থ হয়েছে।
2. **Rust/Tauri compile:** Rust toolchain ছাড়া `preferences.rs` ও invoke registration compile করা যায়নি।
3. **Windows বাস্তব পরীক্ষা:** Wi-Fi/Bluetooth, UI Automation, window control, screenshot, recording, native voice এবং installer Windows 11-এ verify করতে হবে।
4. **Live AI provider:** আসল Gemini/Grok API key দিয়ে provider availability, model support, latency, rate limit এবং tool round-trip যাচাই করতে হবে।
5. **Weather forecast/rain probability:** বর্তমান weather path current conditions দেয়; forecast/rain probability এখনও matrix-এ PARTIAL।
6. **OCR:** dedicated OCR engine/package বর্তমানে enabled নয়; screenshot vision path থাকলেও OCR visible text extraction অসম্পূর্ণ।
7. **Performance history:** বর্তমান system snapshot আছে; CPU/health trend/history এখনও PARTIAL।
8. **Installer lifecycle:** নতুন source থেকে MSI/EXE rebuild, clean install, update/rollback ও uninstall এই environment-এ করা হয়নি।

## ৫. Completion estimate

একটি নির্ভরযোগ্য একক completion percentage দেওয়া যাচ্ছে না। কারণ feature-level source/tests, local host integration, real Windows hardware, actual provider API এবং installer acceptance—এগুলো আলাদা verification স্তর। Source-এ feature উপস্থিত থাকলেই laptop-এ সেটি কার্যকর প্রমাণ হয় না।

বর্তমান সঠিক অবস্থা:
- Python core ও security/static gates: স্থানীয়ভাবে পরীক্ষিত।
- UI/voice/Settings source changes: যুক্ত এবং regression tests লেখা; npm packages না থাকায় UI test execution হয়নি।
- Tauri preferences module: source-এ যুক্ত; Rust compilation বাকি।
- Windows end-to-end agent: বাস্তব ডিভাইসে এখনো release-certified নয়।

## ৬. Windows-এ পরবর্তী verification checklist

1. Rust stable toolchain, Visual Studio C++ Build Tools, WebView2 এবং Node.js LTS install করুন।
2. `apps/desktop` folder-এ `npm ci` চালিয়ে `npm run verify` চালান।
3. Tauri folder থেকে Windows build/test চালান; নতুন preferences unit tests অন্তর্ভুক্ত আছে কি না নিশ্চিত করুন।
4. Debug/production packaged app-এ Settings থেকে Khulna বদলে অন্য শহর save করে restart দিন; Weather tool একই preference পড়ে কি না যাচাই করুন।
5. English typed command, Bangla command এবং mixed-language command—Home Chat, Voice Panel ও Command Center-এ পরীক্ষা করুন।
6. Voice transcript review করে “কমান্ড হিসেবে পাঠান” চাপুন; Wi-Fi connect বা file operation-এর মতো R2 কাজ ApprovalCard ছাড়া execute না হওয়া নিশ্চিত করুন।
7. Direct Live voice tool-call কেবল allow-listed R0/R1 কাজেই সীমিত থাকে কি না পরীক্ষা করুন।
8. Chrome/Google Search/YouTube, screenshot, screen recording, memory persistence, app restart, MSI install/uninstall পরীক্ষা করুন।

## ৭. Release অবস্থান

এই প্যাকেজটি repaired source code। এখানে নতুন MSI/EXE তৈরি বা Windows release certification দাবি করা হচ্ছে না। সব local evidence, skipped tests এবং environment blocker এই রিপোর্টে লেখা আছে।
