"""05 — Empathy engine: pick HOW to respond, given a fused emotion reading.

This module decides strategy; it never writes the reply (the model does,
under the Soul and the safety preamble). The confidence gate is the heart of
the design: thin or neutral evidence yields NO decision — AURA simply
replies normally instead of performing an emotion it has invented.
"""
from __future__ import annotations

from dataclasses import dataclass

from .context_analyzer import ContextFlags
from .emotion_fusion import FusedEmotion

MIN_CONFIDENCE = 0.50

_STRATEGY: dict[str, str] = {
    "sad": "comfort",
    "frustrated": "deescalate",
    "angry": "deescalate",
    "worried": "reassure",
    "confused": "clarify",
    "happy": "celebrate",
    "excited": "mirror",
    "calm": "steady",
}

_GUIDANCE: dict[str, str] = {
    "comfort": ("Be warm and gentle. Acknowledge how they feel in one short, "
                "kind sentence, invite them to share if they want to, and do "
                "not rush to fix anything or offer medical advice. Keep it brief."),
    "deescalate": ("Stay calm and unhurried; never sound defensive or argue. "
                   "Briefly acknowledge the frustration, then offer ONE clear "
                   "next step at a time."),
    "reassure": ("Be steady and reassuring. Name the concern calmly, then give "
                 "one concrete, doable next step. Avoid empty promises."),
    "clarify": ("Slow down and simplify. Restate the choice or problem in plain "
                "words, offer the two main options if there are two, and ask "
                "which fits — do not dump a long explanation."),
    "celebrate": ("Share their good news briefly and genuinely — one warm "
                  "congratulation — then continue helping with what they need."),
    "mirror": ("Match their energy warmly but stay clear and grounded. "
               "A short enthusiastic acknowledgement, then the useful answer."),
    "steady": ("Keep a relaxed, steady tone. Be concise and reassuring "
               "without inventing enthusiasm."),
}


@dataclass
class EmpathyDecision:
    emotion: str
    confidence: float
    strategy: str
    guidance: str

    def as_dict(self) -> dict:
        return {"emotion": self.emotion, "confidence": self.confidence,
                "strategy": self.strategy}


def decide(fused: FusedEmotion, context: ContextFlags) -> EmpathyDecision | None:
    """None unless the reading is confident and non-neutral."""
    if fused.primary == "neutral" or fused.confidence < MIN_CONFIDENCE:
        return None
    strategy = _STRATEGY.get(fused.primary)
    if strategy is None:
        return None
    guidance = _GUIDANCE[strategy]
    if fused.primary in ("frustrated", "angry") and context.repeated_frustration:
        guidance += (" This same trouble has come up several times — acknowledge "
                     "that once, briefly, before the next step.")
    if fused.primary in ("sad", "worried") and context.sustained_low_mood:
        guidance += (" Their mood has seemed low across recent messages too — "
                     "be extra gentle and patient, without pressure to explain.")
    return EmpathyDecision(emotion=fused.primary, confidence=fused.confidence,
                           strategy=strategy, guidance=guidance)
