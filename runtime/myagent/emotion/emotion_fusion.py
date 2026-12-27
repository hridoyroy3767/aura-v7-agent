"""04 — Emotion fusion: text scores + context trend + voice arousal.

Rules, in order:
1. start from the text scores (the only valence-bearing source);
2. context boosts: repeated frustration adds to frustrated/angry, sustained
   low mood adds to sad/worried, a mood shift trusts the new signal a little;
3. voice arousal RE-WEIGHTS existing candidates only — emotions whose arousal
   prior is close to the measured arousal keep their score, far ones lose a
   little. Voice can never create a candidate from zero (loud != angry);
4. primary/confidence recomputed from the fused scores.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .context_analyzer import ContextFlags
from .text_emotion import EMOTIONS, TextEmotion, confidence_from_scores
from .voice_emotion import AROUSAL_PRIOR, VoiceEmotion


@dataclass
class FusedEmotion:
    scores: dict[str, float]
    primary: str
    confidence: float
    signals: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"primary": self.primary, "confidence": self.confidence,
                "scores": dict(self.scores), "signals": list(self.signals)}


def fuse(text: TextEmotion, context: ContextFlags,
         voice: VoiceEmotion | None = None) -> FusedEmotion:
    scores = {e: float(text.scores.get(e, 0.0)) for e in EMOTIONS}
    signals = list(text.signals)

    # Context strengthens a reading the CURRENT words already started; it
    # never creates one from neutral words. A calm "notepad খোলো" after a
    # frustrating hour is just a calm request — no guessed steering.
    has_signal = text.primary != "neutral"
    if has_signal and context.repeated_frustration:
        scores["frustrated"] += 1.5
        scores["angry"] += 0.5
        signals.append("repeated-frustration")
    if has_signal and context.sustained_low_mood:
        scores["sad"] += 1.0
        scores["worried"] += 0.5
        signals.append("sustained-low-mood")
    if has_signal and context.mood_shift and text.primary in scores:
        scores[text.primary] += 0.5
        signals.append(f"mood-shift:{context.prior_primary}->{text.primary}")

    if voice is not None and voice.arousal is not None:
        arousal = voice.arousal
        for emotion in EMOTIONS:
            if scores[emotion] <= 0:
                continue  # voice re-weights, never invents
            distance = abs(arousal - AROUSAL_PRIOR.get(emotion, 0.4))
            closeness = 1.0 - min(1.0, distance / 0.6)
            scores[emotion] *= 0.85 + 0.30 * closeness
        signals.append(f"voice-arousal:{arousal:.2f}")

    primary, confidence = confidence_from_scores(scores)
    return FusedEmotion(scores=scores, primary=primary,
                        confidence=confidence, signals=signals)
