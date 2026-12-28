"""The task state machine, exactly as the contract draws it.

11 states, 3 terminal. Every transition is checked against the machine, so a bug cannot
put a task into a state the diagram does not have. `awaiting_approval` that expires is
`cancelled` — fail-closed, not "probably fine".
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


class State(str, Enum):
    RECEIVED = "received"
    INTERPRETING = "interpreting"
    PLANNING = "planning"
    POLICY_CHECK = "policy_check"
    AWAITING_APPROVAL = "awaiting_approval"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"


# The contract's arrows, verbatim from AURA_v7_model.json stateMachine.
_TRANSITIONS: dict[State, set[State]] = {
    State.RECEIVED: {State.INTERPRETING},
    State.INTERPRETING: {State.PLANNING, State.FAILED},
    State.PLANNING: {State.POLICY_CHECK, State.FAILED},
    State.POLICY_CHECK: {State.EXECUTING, State.AWAITING_APPROVAL, State.CANCELLED},
    State.AWAITING_APPROVAL: {State.EXECUTING, State.CANCELLED},
    State.EXECUTING: {State.VERIFYING, State.FAILED, State.PAUSED},
    State.VERIFYING: {State.COMPLETED, State.FAILED},
    State.PAUSED: {State.EXECUTING, State.CANCELLED},
    State.COMPLETED: set(), State.FAILED: set(), State.CANCELLED: set(),
}

# Deliberate additions, each one a rule the contract states elsewhere but its diagram omits.
# Kept separate so the drift is visible instead of silent, and asserted in tests/test_task.py.
CONTRACT_EXTENSIONS: dict[State, set[State]] = {
    State.RECEIVED: {State.CANCELLED}, State.INTERPRETING: {State.CANCELLED},
    State.PLANNING: {State.CANCELLED},            # the user can always abort
    State.EXECUTING: {State.CANCELLED,            # ADR: cancel must reach the executor
                      State.AWAITING_APPROVAL},   # a plan with two CONFIRM steps has two cards:
                                                  # one yes runs one action, then the task parks
                                                  # on the next card instead of closing
    State.VERIFYING: {State.CANCELLED, State.EXECUTING},  # a failed check re-runs one step
    State.PAUSED: {State.AWAITING_APPROVAL, State.FAILED},
}

TRANSITIONS: dict[State, set[State]] = {
    k: set(v) | CONTRACT_EXTENSIONS.get(k, set()) for k, v in _TRANSITIONS.items()
}
TERMINAL = {State.COMPLETED, State.FAILED, State.CANCELLED}

# states the UI must be able to show a human decision for
NEEDS_HUMAN = {State.AWAITING_APPROVAL, State.PAUSED}


class IllegalTransition(Exception):
    pass


@dataclass
class Task:
    id: str
    state: State = State.RECEIVED
    steps_done: int = 0
    step_cap: int = 8
    created_at: float = field(default_factory=time.time)
    error_code: str | None = None
    approval_id: str | None = None
    approval_deadline: float | None = None
    history: list[tuple[str, str, float]] = field(default_factory=list)
    #: v13.26.16 — retries of failed steps spent on THIS task (the
    #: Settings → Agent limits "Max replans per task" budget).
    replans_used: int = 0

    def __post_init__(self):
        self.history.append((State.RECEIVED.value, State.RECEIVED.value, self.created_at))

    # ── transitions ────────────────────────────────────────────────────────
    def to(self, nxt: State, *, reason: str = "") -> "Task":
        if nxt not in TRANSITIONS[self.state]:
            raise IllegalTransition(f"{self.state.value} → {nxt.value} is not in the contract's machine")
        now = time.time()
        self.history.append((self.state.value, nxt.value, now))
        self.state = nxt
        if nxt is State.AWAITING_APPROVAL and self.approval_deadline is None:
            self.approval_deadline = now + 120
        return self

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    @property
    def needs_human(self) -> bool:
        return self.state in NEEDS_HUMAN

    # ── the two ways the contract says a task must not silently proceed ─────
    def tick(self, now: float | None = None) -> str | None:
        """Call on a timer. Returns an error code if the task had to be stopped."""
        now = now or time.time()
        if self.state is State.AWAITING_APPROVAL and self.approval_deadline and now >= self.approval_deadline:
            self.error_code = "E_APPROVAL_EXPIRED"
            self.to(State.CANCELLED)
            return self.error_code
        return None

    def count_step(self) -> None:
        self.steps_done += 1
        if self.steps_done > self.step_cap:
            self.error_code = "E_STEP_BUDGET"
            self.to(State.FAILED)


def from_contract(state_machine: list[dict]) -> dict[State, set[State]]:
    """Derive the transition table from the contract data instead of trusting this file."""
    by_name = {s["s"]: s for s in state_machine}
    out: dict[State, set[State]] = {}
    for name, node in by_name.items():
        out[State(name)] = {State(n) for n in node.get("next", [])}
    return out
