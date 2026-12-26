# AURA — local-first Windows desktop agent

AURA is a voice-first desktop agent for Windows. You type or speak a request; AURA plans it,
the runtime policy gate decides what is allowed, the approved step runs, and the result is
verified and reported honestly. Nothing runs without passing the gate. Five destructive
actions — deleting, sending a message, submitting a form, emptying the Recycle Bin and
shutdown — wait for an explicit Allow/Deny confirmation; everything else the policy
allows runs directly on your instruction, and shell access is denied outright.

## What works today

- **Chat + local commands.** Bangla and English input. Offline commands — open apps, YouTube
  playback ("play the first/second/third song"), volume, brightness, mute, settings, wifi /
  bluetooth, weather, screenshots, screen recording, tab listing, diagnostics — run locally,
  instantly, with no API key. Everything else goes to the AI provider you configure.
- **Vision-based screen control (v13.0).** "Click the Settings gear" / "type hello" — spoken or
  typed, in Bangla or English: AURA looks at the screen through the configured vision-capable
  AI, finds the target, and acts on your directive. (Confirmation appears only for the five
  destructive actions listed above — deleting, sending, submitting, emptying the Recycle
  Bin, shutdown.)
- **Three AI providers** — Google Gemini (reasoning + Gemini Live voice), Groq, OpenRouter —
  with real "Test connection" that lists the models your key can use as clickable chips.
- **Voice** — Gemini Live conversation with push-to-talk, transcript editing, and voice-driven
  low-risk PC tools.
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
- `runtime/myagent/` — the Python agent runtime: policy engine, planner, tools (47 verbs),
  research, memory, perception, diagnostics. Frozen into the installer by PyInstaller.
- `contracts/` — generated JSON contracts (IPC ops, tool verbs, voice tools) — the single
  source of truth; regenerate with `scripts/gen_contracts.py`, never hand-edit.
- `tests/` — the Python suite (499 passing + 9 Windows-only skips).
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
