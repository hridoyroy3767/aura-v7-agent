"""P2 live smoke — one real Gemini planning call, fail-closed and secret-safe.

Run it from the Actions tab (workflow_dispatch) or locally with GEMINI_API_KEY
already in the environment:

    python scripts/gemini_smoke.py

House rules, enforced here and covered by tests/test_gemini_smoke.py:
* no key            -> exit 2 with setup help; no request is attempted
* the key is never printed, logged, put in a URL, or written to any file
* output is one fixed ASCII JSON line (model, latency-free plan shape)
* a single bounded call — the product's own retry/fallback decides the outcome
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.orchestration.planner import Planner
from myagent.policy.policy import PolicyEngine, load_registry
from myagent.providers.router import GeminiProvider, Router

# A goal the planner must answer with a real plan (or an honest question).
GOAL = "ডকুমেন্টস ফোল্ডারে aura-smoke.md নামে একটা ফাইলে 'smoke ok' লিখে রাখো"

EXIT_OK, EXIT_FAIL, EXIT_NO_KEY = 0, 1, 2


class SmokeFail(RuntimeError):
    """A gate failure whose message is already safe to print."""


def run_smoke(provider: GeminiProvider) -> dict:
    """One live plan through the real Planner; returns the safe summary dict."""
    planner = Planner(Router([provider]), PolicyEngine(), load_registry())
    try:
        result = asyncio.run(planner.plan(GOAL, lang="bn"))
    except Exception as exc:
        # Provider/planner errors are pre-sanitised by the product (constant
        # summaries, no URLs/headers/bodies), so str(exc) is safe to show.
        raise SmokeFail(f"{type(exc).__name__}: {exc}") from None
    if result.provider != provider.name:
        raise SmokeFail(f"expected provider {provider.name!r}, got {result.provider!r}")
    if not (result.steps or result.blocked or result.question) or result.fallback:
        # `fallback` means the planner had to invent a question because the model
        # itself returned nothing — for this goal that is still a smoke failure.
        raise SmokeFail("live model returned an empty plan for a goal that demands one")
    return {
        "result": "pass",
        "provider": result.provider,
        "model": provider.model,
        "steps": len(result.steps),
        "blocked": len(result.blocked),
        "denied": result.denied,
        "needs_approval": result.needs_approval,
        "question": bool(result.question),
    }


def main() -> int:
    if not os.environ.get("GEMINI_API_KEY"):
        # Fail closed before any provider object or request exists.
        print(json.dumps({
            "result": "no-key",
            "hint": ("GEMINI_API_KEY is not set, so no request was made. "
                     "Add it on GitHub: repo Settings -> Secrets and variables -> "
                     "Actions -> New repository secret named GEMINI_API_KEY."),
        }))
        return EXIT_NO_KEY
    try:
        summary = run_smoke(GeminiProvider())
    except SmokeFail as exc:
        print(json.dumps({"result": "fail", "error": str(exc)}))
        return EXIT_FAIL
    print(json.dumps(summary))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
