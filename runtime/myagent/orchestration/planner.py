"""P2 — planner: turn a goal into typed steps, then let the gate judge them.

Deliberate limits, all from the contract:
* 8 steps max (E_STEP_BUDGET) — a plan that needs more is a plan that needs a human
* every step's verb must exist in the contract; unknown verbs are dropped and reported
* a plan is never executed here: `plan()` returns steps + verdicts for the UI
"""
from __future__ import annotations

from dataclasses import dataclass

from ..errors import StepBudgetExceeded
from ..policy.policy import Decision, PolicyEngine, Verdict
from ..providers.router import Completion, Plan, Router, build_messages, Message
from .local_intents import local_plan

MAX_STEPS = 8


@dataclass
class PlannedStep:
    verb: str
    args: dict
    why: str
    decision: Decision


@dataclass
class PlanResult:
    steps: list[PlannedStep]
    blocked: list[str]
    question: str | None
    provider: str
    needs_approval: int
    denied: int
    # True when the planner invented the question because the model returned
    # nothing at all. Internal signal (never on the wire): the live smoke must
    # still fail on an empty model plan even though the user gets a polite ask.
    fallback: bool = False

    @property
    def executable(self) -> bool:
        return bool(self.steps) and self.denied == 0 and self.needs_approval == 0

    def to_dict(self) -> dict:
        return {"provider": self.provider, "question": self.question, "blocked": self.blocked,
                "steps": [{"verb": s.verb, "args": s.args, "why": s.why, **s.decision.to_dict()}
                          for s in self.steps],
                "needs_approval": self.needs_approval, "denied": self.denied}


_SAVE_PHRASES = ("মনে রাখ", "মনে রেখ", "মনে রাখব", "remember")  # input matching — Bengali-script "remember" stays


def _explicit_save_phrase(goal: str) -> bool:
    g = (goal or "").casefold()
    return any(p.casefold() in g for p in _SAVE_PHRASES)


class Planner:
    def __init__(self, router: Router, engine: PolicyEngine, tools: dict[str, dict]):
        self.router, self.engine, self.tools = router, engine, tools

    async def plan(self, goal: str, *, context: list[Message] | None = None,
                   untrusted_blocks: list[str] | None = None, lang: str = "bn",
                   persona_id: str | None = None,
                   memory_context: list[dict] | None = None,
                   memory_trusted: bool = False,
                   soul: str | None = None,
                   emotion_hint: str | None = None,
                   skill_context: str | None = None,
                   tool_results: dict | None = None) -> PlanResult:
        msgs = build_messages(goal, tools=list(self.tools.values()), context=context,
                              untrusted_blocks=untrusted_blocks, lang=lang, persona_id=persona_id,
                              memory_context=memory_context, soul=soul,
                              emotion_hint=emotion_hint,
                              skill_context=skill_context)
        # v7.1.3 local-first: a pure "open YouTube / open Settings / status" request never
        # touches the network — the steps still flow through the same gate below.
        # v7.4: a consented screen-context request (untrusted_blocks carries the captured
        # window's text) must reach the model with that context — the local shortcuts step
        # aside; they are for ordinary commands, not for this explicit, consented flow.
        local = None if untrusted_blocks else local_plan(goal)
        if local is not None:
            plan, provider = local, "local"
        else:
            completion: Completion = await self.router.complete(msgs, json_mode=True)
            plan = Plan.from_json(completion.text, source=completion.provider)
            provider = completion.provider

        if len(plan.steps) > MAX_STEPS:
            raise StepBudgetExceeded(f"plan has {len(plan.steps)} steps, the cap is {MAX_STEPS}")

        steps: list[PlannedStep] = []
        unknown: list[str] = []
        context_is_untrusted = any(m.untrusted for m in (context or []))
        for s in plan.steps:
            if s.verb not in self.tools:
                unknown.append(s.verb)
                continue
            # v7.7: a memory write needs the user's own explicit instruction in the goal
            # ("remember …"). The model can never author one on its own — enforced here,
            # not just in the prompt. The local-intent path carries the phrase, so it passes.
            if s.verb == "remember_memory" and not _explicit_save_phrase(goal):
                unknown.append("remember_memory (needs the user's explicit 'remember' instruction)")
                continue
            d = self.engine.decide(s.verb, s.args,
                                   untrusted_source=bool(untrusted_blocks) or context_is_untrusted
                                   or (bool(memory_context) and not memory_trusted),
                                   tool_results=tool_results)
            steps.append(PlannedStep(s.verb, s.args, s.why, d))
        question = plan.question
        fallback = False
        if not steps and not question:
            # An empty plan is not a successful answer: with no steps, no blocked note
            # and no question the task would "complete" having done nothing — a fake
            # success. Say honestly that nothing was understood and ask for detail.
            question = "I could not turn that into an action — could you say a bit more?"
            _ = lang
            fallback = True
        return PlanResult(steps=steps, blocked=list(plan.blocked) + [f"unknown verb: {u}" for u in unknown],
                          question=question, provider=provider,
                          needs_approval=sum(1 for s in steps if s.decision.verdict is Verdict.CONFIRM),
                          denied=sum(1 for s in steps if s.decision.verdict is Verdict.DENY),
                          fallback=fallback)
