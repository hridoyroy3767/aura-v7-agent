# ADR-028: Voice and text commands reach the machine — deterministically, before any model

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

The user installed the v7.1.3 build and reported that "open YouTube" (spoken in Bangla) still did nothing,
and laid out the real requirement: a PC agent that opens and plays on YouTube, turns the
volume, works in Settings, sees the screen and the browser tabs. The audit found three
holes, none of them in the action layer (the contract already had `set_volume`,
`capture_window`, `set_wifi_state`, … and the executor implemented them):

1. **Natural speech missed the local matcher.** The spoken sentence carried pronouns
   and politeness words the strict matcher refused — so the utterance fell through to the
   cloud planner, which was unreachable and answered `E_TIMEOUT`.
2. **The voice screen had no way to type a command.** The user typed where they were and
   nothing could possibly happen.
3. **The Live voice model claimed inability** although `open_url`, `set_volume` and more
   were declared as its function tools — a prompt-discipline failure.

## Decision

- **Widen the local matcher, keep the safe bias.** Dressing words (pronouns, politeness,
  imperative endings, Bengali and English) are stripped before exact-target matching, and
  keyword+action pattern families cover volume, songs and tabs. A negation token anywhere
  disarms every local path. New verbs `adjust_volume` (relative, reads-then-writes),
  `play_youtube` (search a real watch link keylessly, fall back to the search page —
  the chosen path is in the evidence), `list_browser_tabs` (read-only UIA tab titles).
  All R0/R1, all judged by the same policy gate; contract ↔ implementation stays
  audit-locked.
- **The screen where the user talks must accept typing.** The voice panel gains a typed
  command box sent as *trusted* UserCommand — typed text is explicit intent. A voice
  a transcript re-submitted via "Send as command" remains *untrusted* (rule 7 stands:
  untrusted content cannot author R2+).
- **The voice prompt names its tools and forbids ability-denial.** Refusing when a tool
  exists is now itself out of policy for the assistant. Approval-requiring verbs (R2+)
  stay out of the voice session and the prompt says so.

## Consequences

- "volume down", "play the song Rupasagar", "show the tabs" work offline, instantly, with
  no cloud call; "open YouTube" survives real sentence shapes.
- Deeper automation (per-tab page text, AI-described screenshots, clicks inside
  Settings) still needs approval or future work (browser extension / vision); those
  limits are documented, not faked.
