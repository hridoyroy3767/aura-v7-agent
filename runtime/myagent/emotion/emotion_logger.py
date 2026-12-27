"""Emotion diagnostics logger: log lines ONLY, by design.

Detected emotions are momentary signals about a person. AURA records one
structured line per analyzed turn in the ordinary runtime log (the same log
that already carries the user's command text for field debugging) and
NOTHING else: no table, no export field, no retention. Anyone reviewing
privacy can verify that by searching the schema for 'emotion' — the only
row is the on/off prefs key.
"""
from __future__ import annotations

import logging

from .emotion_fusion import FusedEmotion

logger = logging.getLogger("aura.emotion")


def log_emotion(session_id: str, fused: FusedEmotion, *, source: str = "text") -> None:
    logger.info("emotion[%s]: %s (%.2f) via %s signals=%s",
                session_id or "main", fused.primary, fused.confidence, source,
                ",".join(fused.signals[:6]))
