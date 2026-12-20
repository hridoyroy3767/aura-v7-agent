# Windows allow-root normalization fix

সর্বশেষ Actions screenshot-এ `tests/test_policy.py::test_path_allow_list_rules` fail করেছে। Windows test runner target path resolve করে `RUNNER~1` 8.3 short-name form-এ, কিন্তু configured allow-root তুলনার আগে resolve করা হচ্ছিল না—তাই বৈধ child path deny হচ্ছিল।

Fix:
- `runtime/myagent/policy/policy.py`: target এবং প্রতিটি configured root—দুটিই expand/resolve করে তুলনা;
- `tests/test_policy.py`: `..` alias root regression test যোগ;
- workflow filter-এ `runtime/myagent/policy/**` নিশ্চিত করা;
- `SBOM.json` regenerate; status/roadmap update.

Local full suite: 218 collected, 217 passed + 1 Windows-only skip. Targeted policy/runtime/SBOM tests pass. Windows Actions rerun এখনও বাকি।

## Apply

ZIP-টি `aura-v7-agent` root-এ extract/replace করুন। GitHub Desktop-এ changes commit করুন, উদাহরণ: `Normalize allow roots on Windows`; তারপর `Push origin` দিন. Actions run শেষ হলে screenshot পাঠান. No API key or Gemini live request required.