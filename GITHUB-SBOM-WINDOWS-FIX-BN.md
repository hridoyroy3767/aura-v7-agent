# Windows SBOM cross-platform fix

স্ক্রিনশটে SBOM freshness test-এর JSON mismatch দেখা যাচ্ছে। Root cause: `scripts/gen_sbom.py` generated `used_by` paths-এ OS-native separator ব্যবহার করত। Linux-এ committed `SBOM.json`-এ `/`; GitHub Windows runner-এ generator `\` লিখত, তাই test mismatch করত—SBOM শুধু stale ছিল না, generator-টাই cross-platform stable ছিল না।

এই patch:
- `scripts/gen_sbom.py`: paths-কে `.as_posix()` দিয়ে canonical করে;
- `tests/test_updater.py`: generated paths-এ Windows separator ঢুকলে regression test fail করবে;
- `SBOM.json`: নতুন generator দিয়ে regenerate;
- `.github/workflows/windows-p1.yml`: SBOM generator/test changes-এ workflow trigger করে;
- `STATUS.md` এবং roadmap: CI diagnosis update.

## Apply

ZIP-টি repo root `aura-v7-agent`-এ extract/replace করুন। GitHub Desktop-এ changed files-গুলো commit করুন, যেমন `Make SBOM output cross-platform stable`, তারপর `Push origin` দিন। এরপর Windows Actions-এ নতুন run দেখুন। Local full Python suite: 216 passed + 1 Windows-only skip. GitHub rerun এখনও প্রয়োজন। কোনো API key/live Gemini call নেই।