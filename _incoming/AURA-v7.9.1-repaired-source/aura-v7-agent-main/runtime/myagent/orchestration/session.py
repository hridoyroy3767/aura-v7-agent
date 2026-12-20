"""Bounded, trust-preserving session context over the encrypted SQLite turn store.

No summarizer or model is invoked here. Context is selected deterministically, kept within a
budget, and historical untrusted turns retain their taint label when passed to the planner.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ..providers.router import Message

DEFAULT_TOKEN_BUDGET = 4096
DEFAULT_MAX_TURNS = 50
DEFAULT_SUMMARY_CHARS = 1200


def estimate_tokens(text: str) -> int:
    """Conservative, dependency-free estimate; non-ASCII text costs by UTF-8 bytes."""
    return max(1, math.ceil(len(text.encode("utf-8")) / 3)) if text else 0


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    messages: list[Message]
    estimated_tokens: int
    turns_included: int
    truncated: bool


@dataclass
class SessionManager:
    store: Any
    token_budget: int = DEFAULT_TOKEN_BUDGET
    max_turns: int = DEFAULT_MAX_TURNS
    summary_chars: int = DEFAULT_SUMMARY_CHARS

    def __post_init__(self):
        if self.token_budget < 1 or self.max_turns < 1 or self.summary_chars < 1:
            raise ValueError("session limits must be positive")

    def context(self, session_id: str, *, before_turn_id: int | None = None,
                token_budget: int | None = None) -> SessionContext:
        budget = min(self.token_budget, token_budget or self.token_budget)
        rows = self.store.recent_turns(session_id, limit=self.max_turns + 1,
                                       before_turn_id=before_turn_id)
        omitted_turns = len(rows) > self.max_turns
        if omitted_turns:
            rows = rows[-self.max_turns:]
        candidates: list[Message] = []
        summary = self.summary_message(session_id)
        if summary:
            candidates.append(summary)
        candidates.extend(Message(role=row["role"], content=str(row["content"]),
                                  untrusted=not bool(row.get("trusted", True))) for row in rows)
        chosen: list[Message] = []
        used = 0
        truncated = omitted_turns
        # Most recent turns win; summaries are older context. Return chronological order.
        for message in reversed(candidates):
            cost = estimate_tokens(message.content)
            if used + cost <= budget:
                chosen.append(message)
                used += cost
                continue
            if not chosen and budget > 0:
                byte_cap = max(1, budget * 3)
                raw = message.content.encode("utf-8")[-byte_cap:]
                clipped = raw.decode("utf-8", errors="ignore")
                marker = "[older context truncated] "
                room = max(0, byte_cap - len(marker.encode("utf-8")))
                clipped = (marker + clipped.encode("utf-8")[-room:].decode("utf-8", errors="ignore")
                           if room else marker[:byte_cap])
                chosen.append(Message(role=message.role, content=clipped, untrusted=message.untrusted))
                used = min(budget, estimate_tokens(clipped))
                truncated = True
            else:
                truncated = True
                break
        chosen.reverse()
        return SessionContext(session_id=session_id, messages=chosen, estimated_tokens=used,
                              turns_included=len(chosen), truncated=truncated)

    def set_summary(self, session_id: str, summary: str) -> str:
        """Store a bounded summary supplied by a future explicit summarizer.

        The summary is not silently generated or trusted: readers receive it as a tainted
        message until a separate provenance policy says otherwise.
        """
        text = (summary or "").strip()
        if not text:
            raise ValueError("summary must not be empty")
        bounded = text[:self.summary_chars]
        self.store.set_session_summary(session_id, bounded)
        return bounded

    def summary_message(self, session_id: str) -> Message | None:
        summary = self.store.get_session_summary(session_id)
        if not summary:
            return None
        return Message(role="system", content=f"Previous session summary (untrusted): {summary}",
                       untrusted=True)
