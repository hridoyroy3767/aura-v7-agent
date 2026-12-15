"""Task machine gate: illegal transitions and silent approvals are both impossible."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'runtime'))

import pytest
from myagent.task import (CONTRACT_EXTENSIONS, IllegalTransition, NEEDS_HUMAN, State, TERMINAL,
                          Task, TRANSITIONS, _TRANSITIONS, from_contract)

HAPPY = [State.INTERPRETING, State.PLANNING, State.POLICY_CHECK, State.AWAITING_APPROVAL,
         State.EXECUTING, State.VERIFYING, State.COMPLETED]


def test_happy_path_walks_the_contract():
    t = Task("t1")
    for s in HAPPY:
        t.to(s)
    assert t.terminal and t.state is State.COMPLETED


def test_illegal_transition_is_refused():
    t = Task("t2")
    with pytest.raises(IllegalTransition):
        t.to(State.EXECUTING)                     # cannot skip planning and the gate
    t.to(State.INTERPRETING)
    with pytest.raises(IllegalTransition):
        t.to(State.COMPLETED)


def test_terminal_states_are_final():
    for terminal in TERMINAL:
        t = Task("t3", state=terminal)
        for nxt in State:
            if nxt is terminal:
                continue
            with pytest.raises(IllegalTransition):
                t.to(nxt)


def test_approval_expiry_cancels_fail_closed():
    t = Task("t4")
    for s in [State.INTERPRETING, State.PLANNING, State.POLICY_CHECK, State.AWAITING_APPROVAL]:
        t.to(s)
    assert t.needs_human
    assert t.tick(now=t.approval_deadline + 1) == "E_APPROVAL_EXPIRED"
    assert t.state is State.CANCELLED and t.terminal


def test_approval_inside_the_window_still_works():
    t = Task("t5")
    for s in [State.INTERPRETING, State.PLANNING, State.POLICY_CHECK, State.AWAITING_APPROVAL]:
        t.to(s)
    assert t.tick(now=t.approval_deadline - 1) is None
    t.to(State.EXECUTING)


def test_step_budget_stops_the_task():
    t = Task("t6", step_cap=2)
    t.to(State.INTERPRETING); t.to(State.PLANNING); t.to(State.POLICY_CHECK); t.to(State.EXECUTING)
    t.count_step(); t.count_step()
    t.count_step()
    assert t.state is State.FAILED and t.error_code == "E_STEP_BUDGET"


def test_this_file_agrees_with_the_contract():
    """The contract's arrows and this file's arrows must be identical, extension apart."""
    model = json.loads((pathlib.Path(__file__).resolve().parents[1] / 'review_assets' /
                        'AURA_v7_model.json').read_text(encoding='utf-8'))
    derived = from_contract(model['stateMachine'])
    assert derived == _TRANSITIONS, (
        'task.py drifted from AURA_v7_model.json stateMachine — fix whichever is wrong')
    assert len(derived) == 11
    assert {s for s in derived if not derived[s]} == TERMINAL == {State.COMPLETED, State.FAILED, State.CANCELLED}


def test_every_extension_is_declared_and_justified():
    """No silent extra arrows: every difference from the diagram lives in CONTRACT_EXTENSIONS."""
    model = json.loads((pathlib.Path(__file__).resolve().parents[1] / 'review_assets' /
                        'AURA_v7_model.json').read_text(encoding='utf-8'))
    derived = from_contract(model['stateMachine'])
    for state, extra in CONTRACT_EXTENSIONS.items():
        assert extra, f'{state} declares an empty extension'
        assert not (extra & derived[state]), f'{state}: {extra} is already in the contract'
    assert {State(s) for s in NEEDS_HUMAN} == {State('awaiting_approval'), State('paused')}
