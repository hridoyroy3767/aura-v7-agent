# AURA আপডেট GitHub-এ পরীক্ষা চালানোর নির্দেশনা

এই workspace-এ সরাসরি GitHub repository/remote নেই এবং GitHub connector-ও সক্রিয় নয়; তাই এখান থেকে push বা Actions run করা সম্ভব নয়। এই পরিবর্তনগুলো GitHub repository-তে push হলে workflow স্বয়ংক্রিয়ভাবে চলবে। কোনো API key দরকার নেই।

## এই আপডেটে কী আছে

- `runtime/myagent/providers/router.py` ও `tests/test_planner.py`: model allowlist/selection এবং mock test.
- `apps/desktop/src-tauri/src/sidecar.rs`: saved Gemini keyring থেকে runtime child-এ bridge.
- `.github/workflows/windows-p1.yml`: provider/planner পরিবর্তনে trigger এবং full Python suite, Windows named-pipe, UI, Rust MSVC compile/tests চালায়।
- `docs/GEMINI_MODELS_BN.md`, `STATUS.md`, roadmap.

## কীভাবে Actions চালু হবে

1. ZIP-টি আপনার AURA repository-র root folder-এ extract করে একই path-এ files replace করুন।
2. GitHub-এ পরিবর্তনগুলো `main` branch-এ push করুন, অথবা pull request খুলুন।
3. GitHub repository → **Actions**-এ `Windows native and provider checks` run দেখুন। `windows-installer.yml`-ও `apps/desktop/**` বা `runtime/**` পরিবর্তন push হলে MSI build করবে।
4. Green run-এর পর MSI artifact Actions run page → **Artifacts**-এ পাওয়া যাবে.

এই ZIP তৈরি হওয়া মানে GitHub test চালানো হয়েছে—এমন নয়। GitHub Actions run result না দেখা পর্যন্ত Windows build/installer-কে যাচাইকৃত বলা যাবে না। Real Gemini call workflow-এ নেই; সব provider tests mock/offline, কোনো key লাগবে না।