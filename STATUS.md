# AURA — build status (final-version cleanup round)

Last updated: 2026-12-24 · v12.0 working round · every number below is reproducible with the
commands in `README.md`.

## Current state

- **Installed product:** the Windows EXE/MSI at the fixed release links contains the v10.1
  build (2026-12-23). Later rounds (v11.0 OpenRouter internet research, v12.0 final cleanup)
  are complete in source and tests; a new installer is produced on explicit user request.
- **Desktop app:** Gen-1 UI on the AURA engine — chat, Providers settings (Gemini / Groq /
  OpenRouter with live model chips), Voice, Memory, Soul, Skills & tools, System Status,
  Logs & Diagnostics. 13 vitest files / 98 tests, `tsc --noEmit` clean, production build
  clean (bundle contains zero non-English UI text and zero legacy product names).
- **Runtime:** 47 verbs, 10 IPC ops, deny-by-default policy engine, offline local intents
  (Bangla + English input), OpenRouter-first web research with DuckDuckGo/Bing fallback,
  encrypted consented memory, self-healing sidecar. 499 pytest passed, 9 skipped
  (Windows-only prerequisites).
- **Voice:** Gemini Live sessions with one-use locked tokens, push-to-talk, transcript
  editing, and 14 curated voice-to-PC tools (R0/R1 only, approval-gated actions excluded).

## v12.0 — final-version cleanup (this round)

Requested by the user: rename every remaining legacy name to AURA; no non-English UI text
and no demo/stub code anywhere in the product; treat this as the final version.

Done:

1. **Legacy name → AURA everywhere.** Window title, HTML title, every user-visible string,
   the internal `window.aura` bridge (renamed from the legacy product name), storage/export file names, the
   confirm header, and code comments. The shipped bundle now contains zero occurrences.
2. **All user-visible text is English.** Settings hints, error messages, runtime replies
   (greetings, confirmations, tool errors, doctor/health summaries, tab/media/screen
   messages), the voice greeting instruction, persona profiles, research prompts (with
   "answer in the user's language"), and the window/HTML titles.
3. **Bangla command understanding is kept** — the local-intent word lists, app-name maps,
   ordinal song selection, "remember …" phrases, secret-field detection and tab input
   matching still accept Bangla input. The model still answers in the language the user
   speaks. Zero capability was removed.
4. **Demo/stub code removed.** The dead first-generation UI (never shipped, ~100 files)
   and its tests were deleted; the in-browser fake engine was replaced by an honest
   "AURA runs as the installed desktop app" answer; "lands next/later" placeholder strings
   became final honest text ("not available in this version"); the dead "add a skill" form
   was removed; the dev-only live relay and the standalone browser-preview artifact were
   deleted; the About page now shows the real desktop host (Tauri 2 / WebView2).
5. **Documentation.** `PRIVACY.md` and `THIRD_PARTY_NOTICES.md` created (the About page
   referenced them); `README.md` rewritten for the final product; this file rewritten in
   English; outdated working documents removed (git history keeps them); ADR titles and
   quoted examples anglicized.

## Known gaps (honest, next work)

- Full vision-based screen control (user-reported) — the next large work item.
- Skills/tasks UI pages are thin (skills registration is not available in this version —
  the page says so).
- Packaged-app acceptance items that can only be verified on a real Windows machine
  (real audio device volume read-back, real radio hardware, live WhatsApp send).

## Verification commands

```bash
cd apps/desktop && npx tsc --noEmit && npx vitest run && npm run build
PYTHONPATH=runtime python -m pytest -q        # 499 passed, 9 skipped
```
