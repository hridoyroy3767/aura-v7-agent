from types import SimpleNamespace

from myagent.diagnostics.health import health_report


class Store:
    def __init__(self, fail=False):
        self.fail = fail
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("secret-like low-level details must not leak")
        return []


class Provider:
    def __init__(self, configured):
        self._configured = configured

    def configured(self):
        return self._configured


def test_no_provider_is_degraded_not_runtime_dead():
    result = health_report(store=Store(), engine=SimpleNamespace(registry={i: i for i in range(14)}),
                           providers=[Provider(False)])
    assert result["alive"] is True
    assert result["status"] == "degraded"
    assert result["checks"]["providers_configured"] == 0
    assert "কোনো AI provider" in result["note"]
    assert "secret-like" not in str(result)


def test_configured_provider_and_core_ready_is_ready():
    result = health_report(store=Store(), engine=SimpleNamespace(registry={i: i for i in range(14)}),
                           providers=[Provider(True)])
    assert result == {"alive": True, "status": "ready",
                      "checks": {"store": True, "policy": True, "providers_configured": 1}}


def test_deep_fts_failure_is_reported_without_exception_details():
    result = health_report(store=Store(fail=True), engine=SimpleNamespace(registry={i: i for i in range(14)}),
                           providers=[Provider(True)], deep=True)
    assert result["alive"] is True
    assert result["status"] == "degraded"
    assert result["checks"]["fts"] is False
    assert "unavailable" in result["note"]
    assert "secret-like" not in str(result)


def test_missing_core_component_enters_safe_mode():
    result = health_report(store=None, engine=SimpleNamespace(registry={i: i for i in range(14)}),
                           providers=[Provider(True)])
    assert result["alive"] is False
    assert result["status"] == "degraded"
    assert "মূল উপাদান" in result["note"]
