"""02 — Voice emotion: coarse prosody proxies from level features.

Honesty first: AURA has no local speech-emotion model, and Gemini Live's
audio parameters are not ours to tune. What the shell DOES measure while the
user speaks is the input level stream — from it we can derive energy,
variation and an utterance rate. Those three say something about AROUSAL
(calm/low vs activated/high) and essentially nothing about valence: a loud,
fast voice can be delighted or furious. So this module only ever yields an
arousal estimate; fusion (04) uses it to re-weight text-derived candidates,
never to invent an emotion on its own.

The feature math mirrors what the desktop shell computes from its level
frames (mean / peak / std of input level + transcript chars per second) —
`features_from_samples` is the same math in Python for tests and reuse.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# Typical arousal per emotion on a 0..1 calm->activated scale (fusion priors).
AROUSAL_PRIOR: dict[str, float] = {
    "excited": 0.90, "angry": 0.85, "frustrated": 0.75, "happy": 0.65,
    "worried": 0.55, "confused": 0.45, "neutral": 0.40, "calm": 0.25,
    "sad": 0.20,
}


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def arousal_band(arousal: float | None) -> str | None:
    """v13.25.11 — honest audio-only label: an ACTIVATION band, never an
    emotion name. Loud/fast cannot distinguish delighted from furious, so
    the audio side reports calm/moderate/activated and fusion owns the
    emotion word."""
    if arousal is None:
        return None
    if arousal < 0.35:
        return "calm"
    if arousal < 0.65:
        return "moderate"
    return "activated"


@dataclass
class VoiceEmotion:
    arousal: float | None          # None = no usable voice signal
    energy: float = 0.0            # mean input level, 0..1-ish
    variation: float = 0.0         # level std-dev (expressiveness proxy)
    rate: float = 0.0              # transcript chars/sec (raw, unnormalized)
    peak: float = 0.0              # v13.25.11: peak amplitude of the segment
    silence_s: float | None = None  # v13.25.11: measured in-segment silence span
    signals: list[str] = field(default_factory=list)
    # v13.25.2 — which inputs actually contributed. Pitch/prosody are NOT
    # measured anywhere in AURA (no pitch tracker exists) and are reported
    # as unavailable by the engine's state view — never invented here.
    used: list[str] = field(default_factory=list)


def features_from_samples(samples: list[float], *, chars: int, seconds: float) -> dict:
    """Aggregate a level-sample run into the feature dict the shell sends."""
    vals = [max(0.0, min(1.5, float(s))) for s in (samples or []) if s is not None]
    if not vals:
        return {}
    mean = sum(vals) / len(vals)
    variance = sum((v - mean) ** 2 for v in vals) / len(vals)
    secs = max(float(seconds or 0.0), 0.1)
    return {"energy": round(mean, 4), "peak": round(max(vals), 4),
            "variation": round(math.sqrt(variance), 4),
            "rate": round(max(int(chars or 0), 0) / secs, 3)}


def analyze_voice_features(features: dict | None) -> VoiceEmotion:
    """Map shell features -> an arousal estimate (or None when absent).

    Normalization is deliberately conservative: mic levels in this app sit
    mostly in 0.05..0.5 while speaking, so energy is scaled x1.6 before
    clamping; rate (chars/sec) is treated as fast past ~16/s, slow under 4/s.
    """
    if not features:
        return VoiceEmotion(arousal=None)
    def _num(key: str) -> float:
        # v13.25.11: non-finite/garbage PCM aggregates are UNAVAILABLE,
        # never silently coerced into a measurement.
        try:
            v = float(features.get(key, 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0
        return v if math.isfinite(v) else 0.0
    energy, variation, rate = _num("energy"), _num("variation"), _num("rate")
    peak = _num("peak")
    silence_s = _num("silence_s") if "silence_s" in features else None
    if energy <= 0 and variation <= 0 and rate <= 0:
        return VoiceEmotion(arousal=None, energy=energy, variation=variation,
                            rate=rate, peak=peak, silence_s=silence_s)
    energy_n = _clamp01(energy * 1.6)
    variation_n = _clamp01(variation * 2.5)
    rate_n = _clamp01((rate - 4.0) / 12.0)
    arousal = round(_clamp01(0.5 * energy_n + 0.3 * variation_n + 0.2 * rate_n), 3)
    signals: list[str] = []
    if energy_n > 0.75:
        signals.append("loud")
    if variation_n > 0.5:
        signals.append("expressive")
    if rate_n > 0.66:
        signals.append("fast")
    elif rate_n < 0.1 and rate > 0:
        signals.append("slow")
    used = [name for name, val in (("energy", energy), ("variation", variation),
                                    ("rate", rate), ("peak", peak)) if val > 0]
    if silence_s is not None:
        used.append("silence_s")
    return VoiceEmotion(arousal=arousal, energy=round(energy, 4),
                        variation=round(variation, 4), rate=round(rate, 3),
                        peak=round(peak, 4),
                        silence_s=(round(silence_s, 3) if silence_s is not None else None),
                        signals=signals, used=used)
