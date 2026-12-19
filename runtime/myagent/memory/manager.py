"""Small explicit CRUD/search layer for user-owned memories; no automatic extraction.

Records live in SQLite. Search is bounded, parameterized substring matching; forgetting remains
soft-delete in the store, so a deleted item never appears in list/search results.
"""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from ..errors import Code, AuraError

MEMORY_KINDS = frozenset({"fact", "preference", "project", "other"})
MAX_MEMORY_CHARS = 2000


@dataclass
class MemoryManager:
    store: Any
    max_chars: int = MAX_MEMORY_CHARS

    def _validate(self, text: str, kind: str) -> tuple[str, str]:
        body = (text or "").strip()
        category = (kind or "fact").strip().lower()
        if not body:
            raise ValueError("memory text must not be empty")
        if len(body) > self.max_chars:
            raise ValueError(f"memory exceeds {self.max_chars} characters")
        if category not in MEMORY_KINDS:
            raise ValueError("unsupported memory kind")
        return body, category

    @staticmethod
    def _require_consent(consent: bool) -> float:
        if consent is not True:
            raise AuraError("explicit user consent is required for memory writes", code=Code.E_POLICY_DENY)
        return time.time()

    def remember(self, text: str, *, kind: str = "fact", source_turn: int | None = None,
                 consent: bool = False) -> str:
        consent_at = self._require_consent(consent)
        body, category = self._validate(text, kind)
        return self.store.add_memory(body, kind=category, source_turn=source_turn,
                                     provenance="user_explicit", consent_at=consent_at)

    def edit(self, memory_id: str, text: str, *, kind: str | None = None,
             consent: bool = False) -> bool:
        consent_at = self._require_consent(consent)
        current = self.store.get_memory(memory_id)
        if current is None:
            return False
        body, category = self._validate(text, kind or current["kind"] or "fact")
        return self.store.update_memory(memory_id, body, category,
                                        provenance="user_explicit", consent_at=consent_at)

    def forget(self, memory_id: str, *, consent: bool = False) -> bool:
        consent_at = self._require_consent(consent)
        return self.store.forget(memory_id, consent_at=consent_at)

    def list(self, *, limit: int = 50) -> list[dict]:
        return self.store.list_memories(limit=max(1, min(int(limit), 100)))

    def search(self, query: str, *, limit: int = 10) -> list[dict]:
        needle = (query or "").strip()
        if not needle:
            return []
        return self.store.search_memories(needle[:200], limit=max(1, min(int(limit), 50)))

    def recall(self, text: str, *, limit: int = 3) -> list[dict]:
        """v7.7 auto-recall: which saved memories are relevant to this line?

        Read-only and conservative: only memories the user saved themselves through an
        explicit, consented write (provenance user_explicit + consent_at) are ever
        recalled, scored by shared words (not guessed), best first. Never invents a
        match — an empty or irrelevant input returns [].
        """
        words = [w for w in (text or "").casefold().split() if len(w) > 2]
        if not words:
            return []
        best: list[tuple[int, dict]] = []
        for item in self.store.list_memories(limit=100):
            if item.get("provenance") != "user_explicit" or not item.get("consent_at"):
                continue
            body = (item.get("text") or "").casefold()
            score = sum(1 for w in words if w in body)
            if score > 0:
                best.append((score, item))
        best.sort(key=lambda pair: (-pair[0], -float(pair[1].get("created_at") or 0)))
        out = []
        for _score, item in best[:max(1, min(int(limit), 10))]:
            out.append({"id": item["id"], "kind": item.get("kind") or "fact", "text": item["text"]})
        return out

    def select_for_context(self, memory_ids: list[str], *, consent: bool = False) -> list[dict]:
        """Resolve only memories the user selected for this one request, with fresh consent."""
        if consent is not True:
            raise AuraError("explicit consent is required to use memory in this request", code=Code.E_POLICY_DENY)
        if not isinstance(memory_ids, list) or not 1 <= len(memory_ids) <= 3:
            raise AuraError("select between one and three memory records", code=Code.E_SCHEMA_INVALID)
        if any(not isinstance(mid, str) or not mid or len(mid) > 80 for mid in memory_ids):
            raise AuraError("memory id is invalid", code=Code.E_SCHEMA_INVALID)
        if len(set(memory_ids)) != len(memory_ids):
            raise AuraError("duplicate memory ids are not allowed", code=Code.E_SCHEMA_INVALID)
        records = [self.store.get_memory(mid) for mid in memory_ids]
        if any(record is None for record in records):
            raise AuraError("a selected memory no longer exists", code=Code.E_SCHEMA_INVALID)
        return [{"id": record["id"], "kind": record["kind"], "text": record["text"],
                 "provenance": record.get("provenance", "legacy")} for record in records if record]
