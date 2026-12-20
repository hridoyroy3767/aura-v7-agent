"""P1 — error recovery: which failed step may run again, and which must stop here.

Rules, all grounded in the contract and the master prompt:

* a retry only ever repeats a **failed** step — completed steps are never re-run
  (the executor loop stops at the first failure; this module decides whether that
  failure gets one more chance);
* only errors that declared themselves ``retryable`` are candidates — a policy
  deny, a schema refusal, or a failed verification is final;
* repeating must be safe: the verb is idempotent or its risk class is R0/R1
  (read / local-reversible), so a second run cannot double-apply an effect;
* one retry, no loops: ``MAX_ATTEMPTS`` counts the first try, so a transient
  failure gets exactly one second attempt and then the task fails honestly.
"""
from __future__ import annotations

from ..errors import AuraError


class Recovery:
    MAX_ATTEMPTS = 2
    SAFE_RISKS = frozenset({"R0", "R1"})

    def allow_retry(self, exc: AuraError, spec: dict | None, attempt: int) -> bool:
        """True only when repeating this exact step is safe and bounded."""
        if not getattr(exc, "retryable", False):
            return False
        if attempt >= self.MAX_ATTEMPTS:
            return False
        if not spec:
            return False
        if spec.get("idempotent"):
            return True
        return spec.get("riskClass") in self.SAFE_RISKS
