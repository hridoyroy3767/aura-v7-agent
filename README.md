# AURA — local-first Windows desktop agent

AURA is a voice-first desktop agent for Windows. You type or speak a request; AURA plans it,
the runtime policy gate decides what is allowed, the approved step runs, and the result is
verified and reported honestly. Nothing runs without passing the gate. Nine actions —
deleting, sending a message, submitting a form, emptying the Recycle Bin, shutdown, and
moving / renaming / copying / zipping files — wait for an explicit Allow/Deny confirmation
that names the exact target; overwriting an existing file asks too (creating a new one
does not). Everything else the policy allows runs directly on your instruction, and
shell access is denied outright.

## What works today

- **Chat + local commands.** Bangla and English input. Offline commands — open apps, YouTube
  playback ("play the first/second/third song"), volume, brightness, mute, settings, wifi /
  bluetooth, weather, screenshots, screen recording, tab listing, diagnostics — run locally,
  instantly, with no API key. Everything else goes to the AI provider you configure.
- **Vision-based screen control (v13.0).** "Click the Settings gear" / "type hello" — spoken or
  typed, in Bangla or English: AURA looks at the screen through the configured vision-capable
  AI, finds the target, and acts on your directive. (Confirmation appears only for the
  actions listed above — the destructive/external verbs, file moves, and overwriting an
  existing file; ordinary commands stay instant.)
- **Three AI providers** — Google Gemini (reasoning + Gemini Live voice), Groq, OpenRouter —
  with real "Test connection" that lists the models your key can use as clickable chips.
- **Voice** — Gemini Live conversation with push-to-talk, transcript editing, and voice-driven
  low-risk PC tools. Voice emotion uses the measured microphone features of the speaker's own
  utterance (energy/variation/peak/rate/silence from real PCM), matched to transcripts in
  spoken order and honestly labeled as inferred — with a text-only fallback whenever the
  match is not plausible.
- **Internet research through OpenRouter** — cited web answers and news; falls back to
  DuckDuckGo + Bing RSS without a key.
- **Memory** — consented, encrypted local store with search, export, and forget/recall
  ("remember …", "do you remember?").
- **Safety** — deny-by-default policy engine (R0–R5 risk classes), single-use approvals
  bound to the exact payload hash, untrusted-content tagging, action audit ledger with
  argument digests, no keylogger, no silent capture. See `docs/threat-model.md` and `docs/adr/`.
- **Installer** — signed-ready Windows EXE + MSI built by GitHub Actions and published at the
  fixed release links (see `RELEASE.md`).

The full product interface is English in this final version. AURA still understands Bangla
commands and answers in the language you speak.

## Repository layout

- `apps/desktop/` — the installed desktop app: React UI (`src/gen1`), Tauri 2 + Rust host
  (`src-tauri`), the Gen-1 bridge and the real Gemini Live voice engine (`src/bridge`).
- `runtime/myagent/` — the Python agent runtime: policy engine, planner, tools (87 verbs),
  research, memory, perception, diagnostics. Frozen into the installer by PyInstaller.
- `contracts/` — generated JSON contracts (IPC ops, tool verbs, voice tools) — the single
  source of truth; regenerate with `python agent/gen_contracts.py`, never hand-edit.
- `tests/` — the Python suite (1441 passing + 21 Windows-only skips, v13.26.47).
- `docs/adr/` — architecture decision records; `PRIVACY.md`, `THIRD_PARTY_NOTICES.md`,
  `RELEASE.md`, `STATUS.md`.

## Local checks

```bash
# Desktop: typecheck, tests, production build
cd apps/desktop
npm ci
npx tsc --noEmit
npx vitest run
npm run build

# Python runtime tests (Python 3.11+)
cd ../..
python -m pip install -r requirements-dev.txt
PYTHONPATH=runtime python -m pytest -q
```

Windows compilation of the Tauri host and the installer build run on the GitHub Actions
Windows runner (`.github/workflows/windows-installer.yml`).

## Verification status (v13.26.47)

Evidence is reported in tiers — a lower tier never upgrades a claim to a higher one:

- **Implemented + automated-test verified** (Linux sandbox, this release): policy gate and
  approval flow (payload-bound tokens, conditional overwrite confirmation, stale-approval
  fail-closed), chat + voice tool paths against fake transports, voice emotion
  contract (text analysis fused with measured audio arousal — energy/variation/rate;
  no valence claim from voice), runtime diagnostics derivation, memory/keyword fallback, contract generation, Dynamic Skill Engine (knowledge + learned skills through the normal
  planner + policy path; executable skills run only behind an OFF-by-default engine toggle + per-digest trust).
  Voice/chat draft approval, marketplace index installs (digest-verified, land disabled) and
  folder-based library sync (Drive/Dropbox) included.
  Counts: pytest 1441 passed / 21 skipped, vitest 338 passed, `tsc --noEmit` clean,
  `audit.sh` 93 passed / 0 failed / 1 skipped.
- **Mock verified only**: provider HTTP shapes, Gemini Live token minting (error surfaces are
  real HTTP errors; a successful live session needs a real key + network), screen capture /
  OCR / UIA backends behind injected fakes.
- **Windows-integration tested**: the gated suites `tests/test_window_activation_win11.py`
  (real Chrome / YouTube / Settings / foreground) and `tests/test_windows_half.py` exist and
  are **pending** — they skip unless run on real Windows with `AURA_WIN_IT=1`. No result from
  them is claimed for v13.26.47.
- **Not yet verified on hardware for this release**: microphone measurement, device
  selection/fallback, voice interruption/reconnect, window foregrounding, volume/brightness
  honesty on real devices. Each must be exercised on the target machine before it is
  called working.

Known limitations: voice emotion fuses text analysis with measured audio arousal
(energy/variation/rate from the level stream), but valence is never inferred from
voice alone — a loud, fast voice can be delighted or furious, so that part stays
deliberately unavailable, never guessed; folder move/rename evidence reports bytes as unavailable; a same-size,
different-content edit between the approval banner and the yes is not detected (target
size + path are pinned, not a content hash).
