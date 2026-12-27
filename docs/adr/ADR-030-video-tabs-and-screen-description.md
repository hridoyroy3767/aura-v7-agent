# ADR-030 — Real video files, readable tabs, and a consented screen description

**Status:** Accepted · 2026-12-19 · v7.4.0

## Context

v7.3 shipped screenshots and short GIF clips plus live weather. The user's next
list was explicit: "long screen recording (as a video file)", "reading the text inside a
browser tab", and "AI description of what is on the screen". Each one needed a real
capability, not a relabel — and the safety rules (R2 cards, untrusted text,
no uploads outside an approved verb) had to keep holding.

## Decision

1. **Real video files (mp4) for `record_screen`, now 2–120 s.** The pinned
   `imageio-ffmpeg==0.8.2` package carries an ffmpeg binary (win_amd64 wheel on
   PyPI). Frames stream straight into the encoder at 8 fps and half resolution —
   the file grows on disk while memory stays flat. No package installed → the
   old animated GIF path remains, honestly capped at 10 s and labelled. The
   bound was raised in the contract (2..120) and enforced before any capture.

2. **Tab text via "Aura's own browser" (`tabview`).** The user's directive
   allows the agent "its own browser or my Chrome". Reading text out of the
   user's own Chrome tabs is impossible without a bridge we do not have — so
   `open_url` gained `managed: true`: the link opens in **Aura's own Chromium
   window** (Playwright persistent profile under `AURA_HOME/browser-profile`,
   never touching the user's Chrome profile) whose tabs `read_page` can then
   read by id, title fragment, or "current". A plain URL keeps the old
   server-side fetch path (which covers public pages in their own Chrome too).
   Playwright/Chromium missing → both routes degrade with an actionable hint;
   text is capped at 24 000 chars and stays untrusted evidence (policy rule 7).

3. **`explain_screenshot` (R2, CONFIRM) — the pixels only leave the machine on
   this verb, after the user's card click.** No path → capture fresh; a given
   path must be a `.png` under AURA_HOME (so the provider can never be used to
   exfiltrate an arbitrary file). The description is labelled AI-generated and
   the prompt demands "only what is visible, no guessing". Providers gained a
   separate `describe_image` (Gemini inline_data / xAI image parts) — the text
   planner itself stays text-only exactly as providers/router.py demands. The
   Router tries each configured provider and sanitises every error.

4. **Screen-context consent flow keeps priority.** A consented
   `use_screen_context` request carries the captured window's OCR text into the
   model; the local shortcuts step aside for that explicit flow (planner gate).

## Consequences

- A 2-minute recording is now one small mp4 on the user's disk; GIF is a
  labelled fallback, not the product.
- "read this tab's text" works for tabs opened in Aura's browser; tabs in the
  user's own Chrome are covered by URL re-fetch (public pages) — login-walled
  personal tabs remain out of reach, by design.
- "what is on the screen" is now a two-click conversation: one CONFIRM card, then a
  plain-Bengali description. The card copy names exactly what leaves the machine.
- CI installs requirements-dev, so Windows CI exercises the real mp4 encoder and
  the GIF fallback both.

## Alternatives considered

- *Uploading screenshots to the live voice relay for description* — rejected:
  the relay has no approval-card surface; R2 needs one.
- *Chrome DevTools Protocol into the user's running Chrome* — rejected: it
  would need to relaunch their browser with a debug port; their own Chrome is
  left untouched.
- *Holding all frames in memory and encoding at the end* — rejected: that is
  the memory bomb streaming exists to avoid.
