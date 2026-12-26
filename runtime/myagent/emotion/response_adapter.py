"""06 — Response adapter: turn an empathy decision into planner guidance.

The adapter's output is a short instruction block for the model (rendered
after the Soul, still under the safety preamble). It deliberately tells the
model NOT to announce the detected emotion — naming feelings back at people
("you seem sad") usually lands wrong; reflecting them in tone does not. The
detected label is a signal for tone, never a claim to state as fact.
"""
from __future__ import annotations

from .empathy_engine import EmpathyDecision


def build_hint(decision: EmpathyDecision | None) -> str | None:
    if decision is None:
        return None
    pct = round(decision.confidence * 100)
    return (
        f"Emotion awareness: from the user's own words there is a signal they may be "
        f"feeling {decision.emotion} (about {pct}% confidence — a signal, not a certainty). "
        f"{decision.guidance} Do not name or announce the detected emotion; simply let the "
        f"reply's tone reflect it. Safety and task rules above still win any conflict."
    )
