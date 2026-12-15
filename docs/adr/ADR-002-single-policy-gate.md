# ADR-002 — একটাই পলিসি গেট, deny-by-default

**Status:** accepted · **Lock:** hard · **Owner:** architect (P0)

## Context

Two places that can say yes is the same as no gate at all; the second one is always the one that gets forgotten.

## Decision

Exactly one function decides: PolicyEngine.decide(). Default is deny. Verdict comes from verb class + scope + token — never from model-authored risk labels or keyword matching.

## Consequences

- Risk labels in the model output are ignored for policy purposes (they are hints for the UI only).
- Unknown verb, unknown scope, malformed name → DENY with a code.
- Every new verb inherits its class from the contract file, not from code.

## What is in the repository now

- code: `runtime/myagent/policy/policy.py`
- test: `tests/test_policy.py — 64 adversarial cases, 0 bypass`

## What would force a revisit

If per-tenant policy ever exists, it becomes a second *input* to this one function, not a second gate.
