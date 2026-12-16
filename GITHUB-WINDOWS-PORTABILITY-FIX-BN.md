# Windows pytest portability patch

সর্বশেষ GitHub screenshot-এ দুটি Windows-only test assumption ধরা পড়েছে:

1. `tests/test_policy.py`-এর allow-list test root `/home/user/Documents` hard-coded ছিল। Windows runner-এ সেটি `WindowsPath`-এ পরিণত হয়ে expected allow-path match করেনি। এখন system temp directory থেকে test root তৈরি হয়।
2. `tests/test_runtime.py`-এর দুইটি Bengali file assertion locale-default encoding-এ পড়ছিল; Windows locale-এ `UnicodeDecodeError` হয়েছে। এখন `encoding="utf-8"` স্পষ্ট করা হয়েছে।

`.github/workflows/windows-p1.yml`-এ এই test files-ও trigger path হিসেবে যোগ হয়েছে।

Local targeted tests: `tests/test_runtime.py` + `tests/test_policy.py` = 22 passed. Full suite = 216 passed + 1 Windows-only skip. Windows Actions rerun এখনও বাকি।

## Apply

ZIP-টি `aura-v7-agent` root-এ extract/replace করুন। GitHub Desktop-এ changed files commit করুন, যেমন `Fix Windows test paths and UTF-8 reads`; তারপর `Push origin` দিন। নতুন Windows Actions run দেখে ফল পাঠান। No API key বা live Gemini request লাগে না.