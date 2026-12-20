"""Aggregate runtime health without confusing provider outage with process failure.

The health endpoint is intentionally metadata-only: it reports booleans/counts and a fixed
user-facing notice, never provider credentials, prompts, URLs, or exception strings.
"""
from __future__ import annotations

from typing import Any

from ..policy.policy import load_registry


CORE_CHECKS = ("store", "policy")


def health_report(*, store: Any, engine: Any, providers: list[Any], deep: bool = False) -> dict:
    """Return a stable HealthReport-shaped dict.

    `alive` means the local runtime can safely accept work, not that a cloud model is
    configured or reachable. Provider health is a degraded capability, never a safe-mode
    trigger. A deep FTS failure is reported as degraded while the rest of the runtime stays up.
    """
    # "policy" means: the engine carries exactly the contract's verbs — no partial load,
    # no invented extras. The contract is read live; a missing/unreadable contract is a
    # fail-closed False, never a default "fine".
    try:
        contract_verbs = set(load_registry())
    except Exception:
        contract_verbs = set()
    registry = set(getattr(engine, "registry", None) or {})
    checks: dict[str, bool | int] = {
        "store": store is not None,
        "policy": bool(engine is not None and contract_verbs and registry == contract_verbs),
        "providers_configured": sum(1 for provider in providers if provider.configured()),
    }
    if deep:
        try:
            # A harmless bounded query; no user text is needed for a capability check.
            store.search("health_probe")
            checks["fts"] = True
        except Exception:
            checks["fts"] = False

    alive = all(bool(checks[name]) for name in CORE_CHECKS)
    issues = []
    if not checks["providers_configured"]:
        issues.append("কোনো AI provider কনফিগার করা নেই; পরিকল্পনা তৈরি করা যাবে না।")
    if checks.get("fts") is False:
        issues.append("পূর্ণ-পাঠ অনুসন্ধান সাময়িকভাবে unavailable।")
    if not alive:
        issues.insert(0, "রানটাইমের একটি মূল উপাদান প্রস্তুত নয়।")
    return {
        "alive": alive,
        "status": "ready" if not issues else "degraded",
        "checks": checks,
        **({"note": " ".join(issues)} if issues else {}),
    }
