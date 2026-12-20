# AURA v7.4 — Source Repair & Verification Report (2026-12-19)

## Scope
This repair package is based on the uploaded `aura-v7-agent-main` source archive. The application architecture and feature code were retained. The repair focused on stale repository audit tooling that no longer matched the v7.4 source.

## Repairs made

1. `audit.sh` now compares the generated tool contract against the current source model instead of hard-coding the obsolete 14-verb count. Current model and generated contract both contain 37 verbs.
2. The unsafe-shell audit no longer flags every use of `subprocess` as dangerous. It explicitly rejects `os.system`, `os.popen`, `shell=True`, and raw `exec(...)`, and separately requires `subprocess.Popen` calls to declare `shell=False`.
3. Missing Node dependencies are reported as SKIP with the exact `npm ci` prerequisite instead of a misleading typecheck/test failure.
4. Health and live-voice audit assertions were aligned with the current provider-degraded health model and the current Gemini Live `ToolInvoke` bridge.
5. The old v7.1 implementation plan now carries a prominent historical-snapshot warning so its obsolete gap table is not mistaken for current v7.4 status.

## Verification performed in this environment

- `bash agent/audit.sh`: PASS, 11/11.
- `python scripts/smoke_e2e.py`: PASS, all 6 pipeline checks.
- `python scripts/dev_bridge_check.py`: PASS, 11/11 real-socket checks.
- `python -m pytest -q -k 'not real_playwright_reads_fills_and_submits_a_local_page'`: PASS; all selected tests passed. The one deselected browser E2E test needs the matching Playwright Chromium binary.
- Full browser E2E could not run because the environment could not download Chromium (network DNS unavailable).
- Desktop `npm run verify` could not run because `node_modules` is not present and package installation could not reach the network. Run `npm ci` and `npm run verify` on the Windows development machine.
- Windows Tauri/MSVC build, installed-app startup, hardware Wi-Fi/Bluetooth, audio, camera/microphone, live Gemini/Grok API calls, and real screen-recording hardware were not tested in this Linux sandbox. Do not treat CI compile evidence as proof of the user's installed app behavior.

## Important product boundaries

- AURA v7.4 has 37 contract verbs and a 10-operation IPC contract; this is not equivalent to unrestricted control of every Windows feature.
- The development live-voice relay exposes a curated R0/R1 tool set. The packaged native Gemini Live token currently locks `tools: []`; therefore packaged voice-to-PC-action calling is NOT_CONNECTED and must not be advertised as working. Higher-risk actions, including Wi-Fi/Bluetooth changes and screen recording, require the text/command workflow and its approval gate.
- Screen capture is request-driven; this is not continuous hidden monitoring. Screen recording is bounded and approval-gated.
- Memory persists conversations and supports explicit memory management/selection; it does not silently auto-save every detail as trusted memory.
- Wake-word activation is not implemented. Live voice requires explicit microphone consent and configured provider credentials. The packaged native voice path is tool-free; voice-driven PC control needs a follow-up implementation and Windows acceptance test.
- `open_url` opens the system default browser. Managed AURA Chromium is a separate browser context and does not reuse the user's Chrome profile.

## Recommended Windows verification

```powershell
cd apps/desktop
npm ci
npm run verify
cd ..\..
py -3.11 -m pip install -r requirements-dev.txt
py -3.11 -m pytest -q
bash audit.sh
```

Then build/install the MSI using the repository's Windows workflow and test on the actual laptop with a configured provider key. Never put API keys in source files or screenshots.
