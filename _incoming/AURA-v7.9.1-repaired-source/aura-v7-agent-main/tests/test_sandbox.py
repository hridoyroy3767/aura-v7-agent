"""P7 — the sandbox ceiling: limits that are observable, and stops that leave a trace."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.errors import AuraError, Code
from myagent.security.sandbox import Ceiling, SandboxEscape


def test_a_fresh_ceiling_lets_a_short_task_through():
    c = Ceiling(max_seconds=5, max_steps=3)
    c.step(); c.step()
    assert c.steps == 2 and c.tripped is None and c.payload_ok(1024)


def test_the_step_budget_stops_at_eight_and_reports_the_contract_code():
    c = Ceiling(max_steps=8)
    for _ in range(8):
        c.step()
    with pytest.raises(AuraError) as e:
        c.step()
    assert e.value.code is Code.E_STEP_BUDGET


def test_wall_clock_overrun_is_a_sandbox_escape_not_a_timeout():
    c = Ceiling(max_seconds=-1)          # already over budget
    with pytest.raises(SandboxEscape) as e:
        c.check()
    assert e.value.code is Code.E_SANDBOX_ESCAPE
    assert e.value.retryable is False


def test_once_tripped_every_later_call_is_refused():
    c = Ceiling(max_seconds=-1)
    with pytest.raises(SandboxEscape):
        c.check()
    c.max_seconds = 999                  # raising the limit does not un-kill a killed task
    with pytest.raises(SandboxEscape):
        c.check()


def test_an_oversized_payload_is_named_and_refused():
    c = Ceiling(max_payload_bytes=64)
    assert c.payload_ok(64) is True
    assert c.payload_ok(65) is False
    assert "65 bytes" in c.tripped


def test_kill_is_sticky_and_recorded():
    c = Ceiling()
    c.kill("operator pressed stop")
    with pytest.raises(SandboxEscape):
        c.check()
    assert c.report()["tripped"] == "operator pressed stop"


def test_the_report_does_not_claim_os_isolation():
    """The honest sentence has to be in the artefact, not only in a docstring."""
    rep = Ceiling().report()
    assert "not built" in rep["os_isolation"]
