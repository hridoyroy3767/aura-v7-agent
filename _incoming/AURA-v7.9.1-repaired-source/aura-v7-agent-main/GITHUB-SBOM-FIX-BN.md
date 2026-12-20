# GitHub Actions SBOM failure fix

দ্বিতীয় Windows run-এ `/tmp` সমস্যা আর ছিল না। Screenshot-এর নিচের বড় JSON diff হলো `tests/test_updater.py::test_sbom_lists_every_third_party_import_and_is_regenerable`—source dependency/import metadata বদলেছে, কিন্তু `SBOM.json` regenerate/update হয়নি বলে test fail করেছে।

এই update-এ:
- `SBOM.json` নতুন source থেকে regenerate করা হয়েছে;
- `.github/workflows/windows-p1.yml`-এর path filter-এ `SBOM.json` যোগ, যাতে ভবিষ্যতে SBOM-only change হলেও Windows workflow trigger হয়;
- `STATUS.md` ও roadmap-এ GitHub ফল নথিভুক্ত।

## Apply

ZIP-টি `aura-v7-agent` root-এ extract/replace করুন। GitHub Desktop-এ 4টি changed file দেখে commit করুন, যেমন `Refresh generated SBOM for provider changes`; তারপর `Push origin` দিন. Push হলে Windows workflow আবার চলবে. `SBOM.json`-এর freshness test local-এ pass করেছে; নতুন GitHub run এখনও বাকি। No API key বা live Gemini request প্রয়োজন নেই.