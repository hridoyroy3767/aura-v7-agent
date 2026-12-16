"""P7 — the sandbox ceiling. What the runtime is allowed to consume, and what happens after.

Honest scope: this is *resource* isolation enforced in-process — wall-clock deadline, payload
size cap, step budget, and a kill switch. It is **not** OS process isolation: the contract's
Windows Job Object / restricted-token claim needs the Rust host and a compiled target. The
process-lifetime half (kill-on-close Job Object) now lives in the Rust host —
`src-tauri/src/sidecar/job.rs`, CI-tested; restricted-token/resource isolation is still not
built here. This module exists so that a runaway tool is stopped deterministically and the
stop is recorded, not so that a claim of "sandboxed" can be made loosely.

The rule it enforces: a limit that cannot be observed is not a limit. Every stop leaves a trace.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..errors import AuraError, Code

#: ceilings taken from the contract; changing one changes a documented promise
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_STEPS = 8
MAX_FRAME_BYTES = 1_000_000


class SandboxEscape(AuraError):
    """A tool tried to exceed a ceiling. Not retryable: the caller is the problem."""
    code = Code.E_SANDBOX_ESCAPE


@dataclass
class Ceiling:
    """The limits for one task. `kill()` flips `tripped` and is checked at each step."""
    max_seconds: float = 60.0
    max_steps: int = MAX_STEPS
    max_payload_bytes: int = MAX_PAYLOAD_BYTES
    started: float = field(default_factory=time.monotonic)
    steps: int = 0
    tripped: str | None = None

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def check(self) -> None:
        """Call between steps. Raises the contract's escape code the moment a limit is hit."""
        if self.tripped:
            raise SandboxEscape(f"killed: {self.tripped}")
        if self.elapsed() > self.max_seconds:
            self.tripped = f"wall-clock {self.elapsed():.1f}s > {self.max_seconds}s"
            raise SandboxEscape(self.tripped)
        if self.steps >= self.max_steps:
            self.tripped = f"step budget: {self.steps} >= {self.max_steps}"
            raise AuraError(self.tripped, code=Code.E_STEP_BUDGET)

    def step(self) -> None:
        # check first, then count: `max_steps=8` must allow exactly eight steps and refuse
        # the ninth — an off-by-one here would refuse a legal plan (MAX_STEPS is 8).
        self.check()
        self.steps += 1

    def payload_ok(self, nbytes: int) -> bool:
        if nbytes > self.max_payload_bytes:
            self.tripped = f"payload {nbytes} bytes > {self.max_payload_bytes}"
            return False
        return True

    def kill(self, reason: str) -> None:
        self.tripped = reason

    def report(self) -> dict:
        return {"seconds": round(self.elapsed(), 3), "steps": self.steps, "max_steps": self.max_steps,
                "tripped": self.tripped,
                "os_isolation": "kill-on-close Job Object in Rust host; restricted-token not built"}
