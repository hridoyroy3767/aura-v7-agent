# ADR-007 — Official API first, browser automation second

**Status:** accepted · **Lock:** soft · **Owner:** architect (P0)

## Context

Automation breaks on redesign; APIs have contracts and rate limits we can honour.

## Decision

Prefer an official API (mail, calendar) over driving a browser with Playwright. Browser automation is the fallback for sites that have no API.

## Consequences

- Some features need OAuth apps and user consent flows.
- Browser-driven paths carry an untrusted boundary and must flag their output.

## What is in the repository now

- code: `runtime/myagent/tools/messaging.py` — `TRANSPORTS` records the official transport per
  channel (mail → API/SMTP, telegram → Bot API) and marks `whatsapp`/`sms` as **not wired**;
  `Outbox` stores the exact draft bytes and refuses a second send of the same draft.
- code: `runtime/myagent/tools/executor.py → _draft_message`, `_send_message`.
- test: `tests/test_windows_verbs.py` — draft is R1 (runs), send is R4 (needs approval), an
  approval for draft A cannot send draft B, a draft cannot be sent twice, and with no backend
  installed the send fails with `E_TOOL_FAILED` rather than reporting a send that never happened.

## What would force a revisit

When a service has no API and the workflow matters more than the breakage rate.
