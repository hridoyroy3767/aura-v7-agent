# ADR-027: A few commands are answered locally, never by the cloud planner

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

On the user's machine the text planner's endpoint was unreachable: every `UserCommand`
waited out the whole envelope budget and came back `E_TIMEOUT` — including
"open YouTube" (spoken in Bangla or English), which needs no intelligence at all, only a browser.
The settings page proves the paradox in one screen: the Gemini key is stored
(`providers configured: 1`), yet opening YouTube depended on calling Google's AI
endpoint — the exact host the network could not reach. The product already brands
itself LOCAL-FIRST BY DESIGN; the planner did not honour that.

## Decision

- **`orchestration/local_intents.py` matches strictly, before any network call.**
  The whole utterance must reduce to a known target after stripping imperative
  dressing words (Bengali and English). Targets: YouTube → `open_url`, Settings →
  `open_windows_settings` (home), status → `get_system_status`. A bare `http(s)` link
  with nothing but dressing around it opens too. Anything richer — "go to YouTube and show my videos",
  "turn off wifi in settings" — is a false-positive risk and stays
  with the model.
- **A faster path to the same gate, never a bypass.** Local steps flow through
  `Planner.plan`'s existing loop: contract membership, budget, then
  `PolicyEngine.decide` per step. Only R0/R1 verbs are produced. `provider: "local"`
  is reported honestly in the plan.
- **The model stays the planner for everything else**, with its existing honest
  failure codes (`E_TIMEOUT` etc.) when the network is down.

## Consequences

- The headline commands work offline and instantly; a dead provider no longer
  hides them behind a 60-second timeout.
- Adding a target means editing one `_TARGETS` map — each entry is a contract verb
  with fixed args, reviewed like any other code.
- Greetings and conversational turns still need the model; when it is unreachable
  they fail honestly. That is accepted: faking conversation locally would be a
  different (and worse) lie.
