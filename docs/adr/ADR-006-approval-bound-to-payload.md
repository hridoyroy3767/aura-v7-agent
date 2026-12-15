# ADR-006 — approval = হুবহু পেলোডের হ্যাশ + নন্স + এক্সপায়ারি

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

"Allow the agent to do this" is not an approval; "allow exactly this file write with exactly these bytes" is.

## Decision

An approval is HMAC(payload_hash | nonce | expiry | scope | session), single-use, ≤120 s, fail-closed on expiry. One byte of payload change invalidates it.

## Consequences

- The approval card must show the exact recipient/path/content — a summary that hides bytes is a defect.
- Replay is a mismatch, not a warning.
- Multi-step plans need one decision per side-effecting step.

## What is in the repository now

- code: `runtime/myagent/policy/policy.py (ApprovalMinter)`
- test: `tests/test_policy.py — tamper, replay, expiry, cross-verb, cross-scope`

## What would force a revisit

No. This is the difference between a gate and a dialog box.
