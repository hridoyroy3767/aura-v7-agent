"""Emotion state: the momentary, in-memory picture per session.

Deliberately NOT persisted: there is no emotion table, no settings row for
state, nothing to export. A restart forgets the mood picture — which is
exactly the privacy posture this feature promises. Bounded both ways
(sessions and snapshots per session) so a long-lived process cannot grow
this without limit.
"""
from __future__ import annotations

import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field


@dataclass
class EmotionSnapshot:
    primary: str
    confidence: float
    scores: dict[str, float] = field(default_factory=dict)
    source: str = "text"             # "text" | "voice" (fusion source label)
    updated_at: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        return {"primary": self.primary, "confidence": self.confidence,
                "source": self.source, "updated_at": self.updated_at}


class EmotionStateStore:
    def __init__(self, *, max_sessions: int = 32, history_per_session: int = 8):
        self._max_sessions = max(1, int(max_sessions))
        self._history = max(1, int(history_per_session))
        self._by_session: "OrderedDict[str, deque[EmotionSnapshot]]" = OrderedDict()

    def record(self, session_id: str, snapshot: EmotionSnapshot) -> None:
        sid = session_id or "main"
        bucket = self._by_session.get(sid)
        if bucket is None:
            bucket = deque(maxlen=self._history)
            self._by_session[sid] = bucket
            while len(self._by_session) > self._max_sessions:
                self._by_session.popitem(last=False)   # evict least-recent session
        else:
            self._by_session.move_to_end(sid)
        bucket.append(snapshot)

    def current(self, session_id: str) -> EmotionSnapshot | None:
        bucket = self._by_session.get(session_id or "main")
        return bucket[-1] if bucket else None

    def history(self, session_id: str) -> list[EmotionSnapshot]:
        return list(self._by_session.get(session_id or "main") or [])

    def clear(self, session_id: str | None = None) -> None:
        if session_id is None:
            self._by_session.clear()
        else:
            self._by_session.pop(session_id, None)
