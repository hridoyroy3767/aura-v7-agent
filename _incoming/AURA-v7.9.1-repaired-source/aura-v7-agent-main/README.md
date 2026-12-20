# AURA — v7 safety-first desktop agent

AURA separates model planning from policy decisions and execution: a model may propose a plan, but the runtime policy gate decides what is allowed. See `AURA_v7_ANALYSIS_bn.md`, `review_assets/AURA_v7_spec.md`, `docs/threat-model.md`, and `STATUS.md` for the architecture and evidence.

> **Verification boundary:** Python and desktop checks below have local evidence. Windows MSVC compilation and a real Windows named-pipe round-trip still require the GitHub Actions Windows runner. Do not treat the app as release-ready until those checks pass. Gemini/Grok live API calls have not been performed; never commit API keys.

## Local checks

```bash
# Desktop: typecheck, tests, and production build
cd apps/desktop
npm ci
npm run verify

# Python tests and repository safety audit (Python 3.11+)
cd ../..
python -m pip install -r requirements-dev.txt
python -m pytest -q
bash audit.sh
```

Some optional or platform-specific tests require their documented runtime dependencies; a Windows-only named-pipe test is expected to skip on Linux/macOS.

For first-time Windows/GitHub Desktop setup, follow [`UPLOAD_TO_GITHUB_BN.md`](UPLOAD_TO_GITHUB_BN.md).

## Windows P1 workflow

`.github/workflows/windows-p1.yml` runs on `windows-latest`. It verifies the desktop UI, Python IPC contract and real named pipe, Rust formatting, the Windows MSVC Tauri host build, and native Rust tests.

To run it manually after this repository has been pushed to GitHub:

1. Open the repository's **Actions** tab.
2. Choose **Windows P1 native checks**.
3. Select **Run workflow** and the branch containing this workflow, then start it.
4. Keep the release/native-host status **PARTIAL** until the run succeeds.

## Secrets and local files

- Store API keys only in the environment or the OS credential store; do not add them to source, screenshots, or commits.
- `.gitignore` excludes local environments, caches, build outputs, databases, uploads, and workspace-only directories.
- `installer/keys.json` is an empty public-key manifest in this package; it contains no private signing key.
