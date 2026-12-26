"""Voice personality: delivery steering for spoken replies.

Honesty note: AURA's voice output is Gemini Live's native audio — there is
no TTS rate/pitch API here to tune (the reference app exposed a voice NAME
only). What we CAN steer is the session instruction: one delivery line the
Live model follows for pace and warmth. This module maps the empathy
decision to that line; empty string means "no steering" (neutral/unknown).
"""
from __future__ import annotations

from .empathy_engine import EmpathyDecision

_DELIVERY: dict[str, str] = {
    "sad": "Speak softly and a little slower, with warm pauses; leave room for the user to share more.",
    "frustrated": "Stay calm and steady, slightly slower and very clear; never sound defensive.",
    "angry": "Stay calm and steady, slightly slower and very clear; never sound defensive.",
    "worried": "Speak gently and reassuringly, unhurried.",
    "confused": "Speak slowly and clearly, in short simple sentences.",
    "happy": "Sound warm and pleased, with lightly brighter energy.",
    "excited": "Match their energy warmly, but stay clear and not loud.",
    "calm": "Speak in a relaxed, steady tone.",
}


def delivery_line(decision: EmpathyDecision | None) -> str:
    if decision is None:
        return ""
    line = _DELIVERY.get(decision.emotion, "")
    return f"Voice delivery: {line}" if line else ""
