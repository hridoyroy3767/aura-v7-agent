"""Shared test isolation.

The provider cooldown breaker (`_vision_cooldown` in providers/router.py)
is deliberately PROCESS-GLOBAL — a dead provider must stay sidelined across
Router instances for the life of the process. That makes provider-named
state leak between tests (a fake "gemini" failing in one test sidelines the
next test's "gemini"). Clear it before every test; tests that exercise the
breaker set it up themselves within the test body.
"""
import pytest


@pytest.fixture(autouse=True)
def _clean_provider_cooldown():
    try:
        from myagent.providers.router import _vision_cooldown

        _vision_cooldown.clear()
    except Exception:  # noqa: BLE001 — isolation must never break collection
        pass
    yield
    try:
        from myagent.providers.router import _vision_cooldown

        _vision_cooldown.clear()
    except Exception:  # noqa: BLE001
        pass
