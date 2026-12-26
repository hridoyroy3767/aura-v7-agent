"""Emotion & Empathy Engine — the coordinator (proposal module 00).

One call per turn: text signals + recent context (+ optional voice arousal)
-> fused reading -> empathy decision -> planner hint + voice delivery line,
with the snapshot kept in memory for the next turn. Pure and synchronous:
no I/O, no provider calls; the caller (runtime) owns gating and logging.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .context_analyzer import analyze_context
from .emotion_fusion import FusedEmotion, fuse
from .emotion_state import EmotionSnapshot, EmotionStateStore
from .empathy_engine import EmpathyDecision, decide
from .response_adapter import build_hint
from .text_emotion import analyze_text
from .voice_emotion import VoiceEmotion, analyze_voice_features
from .voice_personality import delivery_line


@dataclass
class TurnEmotion:
    fused: FusedEmotion
    decision: EmpathyDecision | None
    hint: str | None
    delivery: str
    snapshot: EmotionSnapshot

    def state_view(self) -> dict:
        # v13.25.2 — honest uncertainty + feature availability. Pitch/prosody
        # are never measured in AURA, so they are reported unavailable; the
        # three level features are available only when a voice reading ran.
        # `uncertain` mirrors the empathy gate: neutral or sub-0.50 readings
        # steer nothing and must not be presented as findings.
        from_voice = self.snapshot.source == "voice"
        return {"primary": self.fused.primary,
                "confidence": self.fused.confidence,
                "strategy": self.decision.strategy if self.decision else None,
                "hint": self.hint or "",
                "delivery": self.delivery,
                "source": self.snapshot.source,
                "updated_at": self.snapshot.updated_at,
                "uncertain": self.fused.primary == "neutral" or self.fused.confidence < 0.5,
                "features_available": {"energy": from_voice,
                                       "variation": from_voice,
                                       "rate": from_voice,
                                       "pitch": False,
                                       "prosody": False}}


class EmotionEngine:
    def __init__(self, *, max_sessions: int = 32):
        self.states = EmotionStateStore(max_sessions=max_sessions)
        self._last_view: dict[str, dict] = {}

    def analyze_turn(self, text: str, *, history_texts=(),
                     session_id: str = "main",
                     voice_features: dict | None = None) -> TurnEmotion:
        sid = session_id or "main"
        text_e = analyze_text(text)
        context = analyze_context(list(history_texts or []), text_e)
        voice_e: VoiceEmotion | None = None
        if voice_features:
            candidate = analyze_voice_features(voice_features)
            voice_e = candidate if candidate.arousal is not None else None
        fused = fuse(text_e, context, voice_e)
        decision = decide(fused, context)
        snapshot = EmotionSnapshot(
            primary=fused.primary, confidence=fused.confidence,
            scores=dict(fused.scores),
            source="voice" if voice_e is not None else "text",
            updated_at=time.time())
        self.states.record(sid, snapshot)
        turn = TurnEmotion(fused=fused, decision=decision,
                           hint=build_hint(decision),
                           delivery=delivery_line(decision),
                           snapshot=snapshot)
        self._last_view[sid] = turn.state_view()
        return turn

    def current(self, session_id: str = "main") -> EmotionSnapshot | None:
        return self.states.current(session_id)

    def state_view(self, session_id: str = "main") -> dict | None:
        """Last turn's view for this session (voice setup steering), or None."""
        return self._last_view.get(session_id or "main")

    def clear(self, session_id: str | None = None) -> None:
        self.states.clear(session_id)
        if session_id is None:
            self._last_view.clear()
        else:
            self._last_view.pop(session_id, None)
