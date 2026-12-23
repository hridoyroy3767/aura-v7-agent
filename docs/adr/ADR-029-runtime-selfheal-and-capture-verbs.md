# ADR-029: The runtime self-heals, and the screen/weather verbs stay local and honest

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

The user's screenshot showed "Runtime off — safe mode" with the voice assistant refusing
everything ("I can only talk"). The audit found the action layer healthy but the
*supervision* brittle: one failed first spawn or three process deaths ended in a permanent
safe mode; the health probe ran once (a PyInstaller onefile runtime takes 5–15 s to boot,
so a probe at t=1 s always "proved" it was down); and ↻ re-probed without ever restarting
anything. The wishlist on top: live weather, screenshots, screen recording, Wi-Fi by
conversation, Google search, human-like talk.

## Decision

- **Safe mode is a waiting room, not a graveyard.** The Rust supervisor retries slowly
  (every 30 s) after the rapid 3-attempt budget is spent, and the shell's ↻ runs a new
  `sidecar_restart` (kill + fresh budget + spawn) before re-probing. The frontend also
  re-probes every 8 s while down and says so on the banner. The status chip keeps telling
  the truth throughout — nothing pretends to work before it does.
- **New verbs, same gate (ADR-027's "faster path to the same gate"):**
  - `get_weather` (R0) — wttr.in's keyless JSON; the evidence carries the source URL and
    the service's observation time; a transport or parse failure is `E_TOOL_FAILED`, never
    an invented temperature.
  - `take_screenshot` (R1) — mss frame → stdlib PNG encoder → AURA_HOME/screenshots only.
    No upload path exists in the code.
  - `record_screen` (R2, 2–10 s) — bounded frames → animated GIF (Pillow, pinned) under
    AURA_HOME/recordings. Capture that keeps running is a side effect a human approves.
- **Local intents extend to the new verbs** (weather/screenshot/record/Wi-Fi/Bluetooth/
  Google-search), with the standing rules: negation disarms, "wifi in settings…" stays with
  the model, and an explicit "search" wins over the weather reading of the same words.
  A "connect to wifi" request produces a two-step plan (open the wifi settings page + flip the
  radio) whose R2 step still lands on an approval card.

## Consequences

- A machine that blocked the sidecar with an antivirus scan recovers on its own; the user
  can force it immediately with ↻.
- "what is today's weather", "take a screenshot", "record the screen", "turn on wifi" work typed or
  spoken, offline where the verb allows, and every answer shows its real evidence.
- Long recordings (mp4), per-tab page text and AI vision over screenshots remain future
  work; the voice prompt now says what it *can* do instead of denying ability.
