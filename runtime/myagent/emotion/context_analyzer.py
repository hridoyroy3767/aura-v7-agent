"""03 — Context analyzer: what the recent turns add to a single line.

One frustrated line is a moment; three in a row is a pattern the reply
should respect. This module only reads the user's own recent lines (already
trusted context — never screen text) and derives a few honest trend flags.
It never invents emotions of its own: every flag is a count over the same
text analyzer used for the current line.
"""
from __future__ import annotations

from dataclasses import dataclass

from .text_emotion import TextEmotion, analyze_text

_NEGATIVE = ("frustrated", "angry")
_LOW = ("sad", "worried")


@dataclass
class ContextFlags:
    repeated_frustration: bool = False
    sustained_low_mood: bool = False
    mood_shift: bool = False
    prior_primary: str | None = None

    def as_dict(self) -> dict:
        return {"repeated_frustration": self.repeated_frustration,
                "sustained_low_mood": self.sustained_low_mood,
                "mood_shift": self.mood_shift,
                "prior_primary": self.prior_primary}


def analyze_context(previous_user_texts: list[str], current: TextEmotion) -> ContextFlags:
    """previous_user_texts: oldest -> newest trusted user lines (current line
    NOT included). Looks at most at the last three."""
    recent = [t for t in (previous_user_texts or []) if (t or "").strip()][-3:]
    if not recent:
        return ContextFlags()
    prior_primaries = [analyze_text(t).primary for t in recent]
    prior_primary = prior_primaries[-1]

    _window = prior_primaries + [current.primary]
    frustrated_hits = sum(1 for p in _window if p in _NEGATIVE)
    low_hits = sum(1 for p in _window if p in _LOW)

    return ContextFlags(
        repeated_frustration=frustrated_hits >= 2 and current.primary in _NEGATIVE,
        sustained_low_mood=low_hits >= 2 and current.primary in _LOW,
        mood_shift=(current.primary != prior_primary
                    and prior_primary not in ("neutral",)
                    and current.confidence >= 0.5),
        prior_primary=prior_primary,
    )
