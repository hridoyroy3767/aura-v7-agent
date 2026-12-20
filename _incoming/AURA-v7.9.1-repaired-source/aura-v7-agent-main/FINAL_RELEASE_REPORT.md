# AURA v7.9 — চূড়ান্ত রিলিজ রিপোর্ট (FINAL_RELEASE_REPORT)

**তারিখ:** ২০ ডিসেম্বর ২০২৬ · **শাখা:** `arena/6ca1ff53-aura-v7-agent` · **main:** PR #41–#45 (v7.8 + v7.9 + CI-fix)

## ১. যা এই রিলিজে আছে (সংক্ষেপে)

| দাবি | অবস্থা | প্রমাণ |
|---|---|---|
| ভয়েস → টুল → উইন্ডোজ কাজ (১৮ টুল, R0/R1) | PASS (CI) · ল্যাপটপ pending | contract tests + `windows-p1` run 50578301264 |
| ব্যর্থতার **কারণ** এখন দৃশ্যমান (🔧 লাইন) | PASS | `use-live-voice.ts` + vitest |
| ফ্রজেন রানটাইমে **পুরো স্ট্যাক** (mss/Pillow/ffmpeg/comtypes/pycaw/certifi) | PASS | ফ্রজেন সেলফটেস্ট ১০/১০ exe-র ভেতরে (run 50578301264/50579992485) |
| বাংলা-সহ যেকোনো উইন্ডোজ-ভাষায় netsh পার্সিং | PASS | `test_v79_reliability` বাংলা ফিক্সচার |
| "হাই/কেমন আছো/ধন্যবাদ" তাৎক্ষণিক উত্তর (নেটওয়ার্ক ছাড়া) | PASS | local-intent tests |
| "chrome খোলো" মডেল ছাড়াই | PASS | local-intent tests |
| `system_doctor` — "ডায়াগনস্টিক চালাও" (কোন অংশ/কেন ভাঙা) | PASS (tests) · ল্যাপটপ pending | `test_v79_reliability` |
| `recall_memory` — সংরক্ষিত স্মৃতি খোঁজে, কিছু বানায় না | PASS (tests) · ল্যাপটপ pending | voice set 18, contract twins |
| "মনে রাখো" লাইভে কাজ (memory wiring ফিক্স) | PASS | runtime test |
| ChatGPT/Gemini-স্টাইল **কথোপকথন-ট্যাব** (নতুন/আগের/স্থায়ী/scroll) | PASS | vitest ২২/২২ (HomeChat) |
| চ্যাট-সারফেস পেশাদার চেহারা (ট্যাব-বার + CSS) | PASS (build) · চোখে যাচাই pending | `npm run build` |
| নিরাপত্তা (approval gates, R5-deny, untrusted R0/R1) | PASS | audit.sh ৯০/০/১ + policy tests |
| MSI বিল্ড | **PASS** | run **50579992485**, `AURA-Windows-MSI` **83,547,402 B** (artifact 17347093951) |
| **আপনার ল্যাপটপে সব কাজের প্রমাণ** | **NOT TESTED — আপনার পরীক্ষার অপেক্ষায়** | নিচের §৩ অনুযায়ী |

## ২. গেট (সব সবুজ)

- pytest **351 passed / 8 skipped / 1 deselected** · vitest **133/133** · audit.sh **90 passed, 0 failed, 1 skipped**
- tsc + `npm run build` · smoke_e2e "OK — pipeline works end to end" · dev-bridge **11/11**
- Windows CI `windows-p1` run **50578301264 success** (পূর্ণ পাইথন স্যুট + named-pipe + Rust tests + rustfmt + ফ্রজেন-সেলফটেস্ট)
- MSI run **50579992485 success** → `AURA-Windows-MSI` 83,547,402 B

## ৩. আপনার ল্যাপটপে যা যাচাই করবেন (একটি একটি করে)

MSI ডাউনলোড → ইনস্টল → প্রতিটি ধাপের স্ক্রিনশট পাঠান:

1. **"ডায়াগনস্টিক চালাও"** (হোমচ্যাটে লিখুন) → যদি কিছু ভাঙা থাকে, ঠিক **কোনটা ও কেন** লেখা পাবেন।
2. **"হাই"** — এখন সঙ্গে সঙ্গে উত্তর (E_TIMEOUT নেই)।
3. **ভয়েসে "স্ক্রিনশট নাও"** → হলে ঠিক; না হলে এখন কারণসহ লেখা আসবে (যেমন "mss পাওয়া যায়নি")।
4. **ভয়েসে "ওয়াইফাই তালিকা"** → বাংলা উইন্ডোজেও এখন কাজ করবে।
5. **"chrome খোলো" / "notepad খোলো"** → সঙ্গে সঙ্গে।
6. **"আমার মাম কে?"** → আগে "আমার মাম নাম X" বলে "মনে রাখো" দিয়ে সেভ করুন; তারপর জিজ্ঞেস করুন — সত্যি উত্তর পাবেন, বানানো নয়।
7. **"+" ট্যাব** → নতুন কথোপকথন; ট্যাব বদলালে প্রতিটির **নিজের কথা** ফিরে পাবেন; অ্যাপ বন্ধ করে খুললেও থাকবে।
8. **"ভলিউম ৫০ করো" / "গান থামাও"** → সরাসরি।

## ৪. যা সৎভাবে এখনো NOT TESTED

- উপরের সব **আসল ল্যাপটপে** (CI-তে Windows runner-এ পাস করেছে; আপনার ডিভাইসের প্রমাণ এখনো নেই)
- অডিও-ভয়েস গুণগত মান (মাইক/স্পিকার অভিজ্ঞতা)
- দীর্ঘমেয়াদি স্থিতিশীলতা (দিনের পর দিন চালানো)
- Authenticode স্বাক্ষর (ঐচ্ছিক, সার্টিফিকেট কনফিগ নেই)

## ৫. সীমা (যা এই স্যান্ডবক্স পারেনি)

- কোনো **আসল ভয়েস-কল** বা **আসল কী-রিং রিড** স্যান্ডবক্স থেকে হয়নি; MSI/ইনস্টলেশন সব CI-প্রমাণ।
- GitHub-এর লগ/আর্টিফ্যাক্ট CDN স্যান্ডবক্সে অবরুদ্ধ ছিল — তাই CI ডায়াগনস্টিক `::error::` অ্যানোটেশনের মাধ্যমে আনা হয়েছে।

---
*প্রতিটি PASS-এর পেছনে উপরের রান/টেস্ট-সংখ্যা দেওয়া আছে; কোনো অদেখা PASS দাবি করা হয়নি।*


## Local repair addendum — v7.9.1 source-only changes (2026-12-20)

The latest user-uploaded source tree received an additional local repair pass. This is not a new Windows release and does not supersede the Windows CI/MSI evidence above.

Changes: persistent Khulna weather preference shared between Tauri Settings and Python runtime; shared Bangla/English language detection wired into all three text-command entry points; reviewed voice transcript can enter the normal approval-gated command path only after an explicit user click; resilient per-provider credential-status loading; chat/dashboard readability improvements; localStorage conversation validation; Chromium-missing browser E2E now skips explicitly.

Local checks: Python compileall PASS; Python pytest across all 35 test files in grouped runs: 354 passed / 9 skipped / 0 failed; static `audit.sh` 88 passed / 0 failed / 3 skipped; `smoke_e2e.py` 6/6 PASS; TypeScript/TSX syntax transpile 43 files with no diagnostics. A monolithic pytest invocation did not exit before timeout, so grouped results are the recorded evidence. npm dependency installation was blocked by registry DNS (`EAI_AGAIN`), so React tests/typecheck/build were not run. Rust/Cargo are absent, so new Tauri preference commands were not compiled here. Real Windows hardware and installer acceptance still require the user's Windows 11 environment.
