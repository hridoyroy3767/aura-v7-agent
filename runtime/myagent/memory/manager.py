"""CRUD/search layer for user-owned memories (explicit + consented-automatic).

Records live in SQLite, vault-sealed. Search is hybrid (v13.24): keyword
overlap over the decrypted scan, fused with cosine similarity over
vault-sealed embedding vectors when an embedder is configured — keyword
results keep their exact old order when no vector is available. Forgetting
remains soft-delete in the store (vector row purged with it), so a deleted
item never appears in list/search results.

Automatic extraction (the user-facing "Automatic memory" toggle) writes with
provenance "automatic" — see memory/extract.py. It is the ONLY implicit
write path, it runs only under that toggle, and every row it lands on is
visible and deletable on the Memory page like any other.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any

from ..errors import Code, AuraError
from .embeddings import EmbeddingWorker, cosine

MEMORY_KINDS = frozenset({"fact", "preference", "project", "other"})
MAX_MEMORY_CHARS = 2000

#: Minimum cosine for a vector-only hit to count as "about the same thing".
#: Below this, recency must not rescue an irrelevant memory (STONIC rule).
VECTOR_MIN_COSINE = 0.30

#: Provenance values recall() may surface: what the user typed/said explicitly,
#: plus what the (visible, toggleable) automatic extractor saved for them.
RECALLABLE_PROVENANCE = frozenset({"user_explicit", "automatic"})

#: Page-facing memory categories (Settings → Memory checkboxes) and the
#: runtime kinds they map to — the extraction gate speaks these names.
MEMORY_UI_CATEGORIES = ("semantic", "preference", "episodic", "task_outcome")
KIND_TO_UI_CATEGORY = {"fact": "semantic", "preference": "preference",
                       "project": "task_outcome", "other": "episodic"}
MEMORY_PREFS_KEY = "memory_prefs"
DEFAULT_MEMORY_PREFS = {"automatic": True,
                        "categories": list(MEMORY_UI_CATEGORIES),
                        "retention_days": 0}

#: v9 (reference port) — a memory that looks like a credential is refused loudly.
#: The reference rule, kept intact: secrets never reach the store, encrypted or not.
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(password|passcode|api key|api[_-]?key|token|cookie|secret)\b\s*(is|=|:)"),
    re.compile(r"(?i)\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"\b[a-f0-9]{48,}\b"),
    # v13.26.14 audit: the Settings hint promises card numbers are never
    # stored, but no pattern matched them. Card-length digit runs (13-19;
    # an 11-digit phone number stays allowed) and spaced 4-groups refused.
    re.compile(r"(?a)\b(?:\d{4}[- ]){3}\d{4}\b"),
    re.compile(r"(?a)\b\d{13,19}\b"),
)


def looks_like_secret(text: str) -> bool:
    return any(p.search(text or "") for p in _SECRET_PATTERNS)


def _lexical_score(query: str, text: str) -> float:
    """The store's ranking, mirrored: exact substring +2, each shared word +1."""
    needle = (query or "").casefold().strip()
    if not needle:
        return 0.0
    body = (text or "").casefold()
    score = 2.0 if needle in body else 0.0
    score += sum(1 for w in needle.split() if len(w) > 1 and w in body)
    return score


def _char_grams(s: str) -> set[str]:
    return {s[i:i + 3] for i in range(len(s) - 2)} if len(s) >= 3 else ({s} if s else set())


def _sanitize_memory_prefs(raw: Any) -> dict:
    prefs = dict(DEFAULT_MEMORY_PREFS)
    if not isinstance(raw, dict):
        return prefs
    if isinstance(raw.get("automatic"), bool):
        prefs["automatic"] = raw["automatic"]
    cats = raw.get("categories")
    if isinstance(cats, list):
        prefs["categories"] = [c for c in cats if c in MEMORY_UI_CATEGORIES]
    days = raw.get("retention_days")
    if isinstance(days, bool):
        pass
    elif isinstance(days, (int, float)):
        prefs["retention_days"] = max(0, min(int(days), 3650))
    return prefs


def load_memory_prefs(store: Any) -> dict:
    """The automatic-memory prefs (settings table, key 'memory_prefs') with
    safe defaults: automatic ON (the UI default), all categories, keep forever.
    A corrupt value falls back to defaults rather than breaking chat."""
    try:
        row = store.conn.execute(
            "SELECT value_json FROM settings WHERE key = ?", (MEMORY_PREFS_KEY,)).fetchone()
        if row is None or not row[0]:
            return dict(DEFAULT_MEMORY_PREFS)
        import json as _json
        return _sanitize_memory_prefs(_json.loads(row[0]))
    except Exception:  # noqa: BLE001 — a broken pref must not break a reply
        return dict(DEFAULT_MEMORY_PREFS)


def save_memory_prefs(store: Any, raw: Any) -> dict:
    """Persist sanitized prefs; a positive retention prunes immediately
    (the Settings hint promises exactly that)."""
    import json as _json
    prefs = _sanitize_memory_prefs(raw)
    store.conn.execute(
        "INSERT OR REPLACE INTO settings(key, value_json, schema_version, updated_at) "
        "VALUES(?, ?, 1, ?)",
        (MEMORY_PREFS_KEY, _json.dumps(prefs, ensure_ascii=False), time.time()))
    if prefs["retention_days"] > 0:
        try:
            store.prune_memories(prefs["retention_days"])
        except Exception:  # noqa: BLE001 — retention must never break settings save
            pass
    return prefs


def prune_on_boot(store: Any) -> int:
    """Startup retention pass (v13.26.14): pruning only at prefs-save left
    rows that aged past the limit sitting until the next save. One cheap
    SELECT at boot enforces the same rule continuously; never raises."""
    try:
        days = load_memory_prefs(store).get("retention_days", 0)
        return store.prune_memories(int(days)) if days else 0
    except Exception:  # noqa: BLE001 — retention must never break boot
        return 0


@dataclass
class MemoryManager:
    store: Any
    max_chars: int = MAX_MEMORY_CHARS
    # v13.24 — optional embedder (GeminiEmbedder in production, fakes in tests).
    # None/unconfigured => keyword search only, exactly the pre-v13.24 behaviour.
    embedder: Any = None

    def __post_init__(self) -> None:
        self._worker: EmbeddingWorker | None = None

    # ── vectors ────────────────────────────────────────────────────────────
    def _enqueue_embedding(self, memory_id: str, text: str) -> None:
        if self.embedder is None:
            return
        try:
            if self._worker is None:
                self._worker = EmbeddingWorker(self.store, self.embedder)
            self._worker.enqueue(memory_id, text)
        except Exception:  # noqa: BLE001 — vectorizing must never break a save
            pass

    def flush_embeddings(self) -> int:
        """Drain queued vector jobs now (tests/backfill seam); 0 when idle."""
        if self._worker is None:
            return 0
        try:
            return self._worker.drain_now()
        except Exception:  # noqa: BLE001
            return 0

    def embedding_stats(self) -> dict:
        enabled = bool(self.embedder is not None and self.embedder.configured())
        indexed = 0
        last_indexed_at = None
        if self.embedder is not None:
            try:
                indexed = self.store.count_memory_embeddings(self.embedder.model)
            except Exception:  # noqa: BLE001
                indexed = 0
            try:  # v13.25.10: honest "last indexing" from the ledger column
                row = self.store.conn.execute(
                    "SELECT MAX(created_at) FROM memory_embeddings WHERE model=?",
                    (self.embedder.model,)).fetchone()
                last_indexed_at = row[0] if row and row[0] is not None else None
            except Exception:  # noqa: BLE001
                last_indexed_at = None
        return {"enabled": enabled,
                "model": getattr(self.embedder, "model", None),
                "indexed": indexed,
                "last_indexed_at": last_indexed_at,
                "total": self.store.count_memories()}

    def backfill_embeddings(self) -> dict:
        """Vectorize every memory that lacks a vector for the current model
        (the Memory page's Reindex). Synchronous and honest about the count;
        without an embedder it reports the lexical-only truth."""
        stats = self.embedding_stats()
        if not stats["enabled"]:
            return {**stats, "backfilled": 0, "mode": "lexical"}
        model = self.embedder.model
        known = set(self.store.all_memory_embeddings(model))
        missing = [m for m in self.store.list_memories(limit=300) if m["id"] not in known]
        done = 0
        for i in range(0, len(missing), 20):
            chunk = missing[i:i + 20]
            vecs = self.embedder.embed([m["text"] for m in chunk])
            if not vecs:
                break
            for item, vec in zip(chunk, vecs):
                self.store.set_memory_embedding(item["id"], model, vec)
                done += 1
        return {**self.embedding_stats(), "backfilled": done, "mode": "hybrid"}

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
                 consent: bool = False, confidence: float = 1.0) -> str:
        consent_at = self._require_consent(consent)
        body, category = self._validate(text, kind)
        if looks_like_secret(body):
            raise AuraError("this looks like a password/key/token — secrets are never stored in memory",
                            code=Code.E_SCHEMA_INVALID)
        conf = float(confidence) if isinstance(confidence, (int, float)) else 1.0
        conf = min(1.0, max(0.1, conf))
        memory_id = self.store.add_memory(body, kind=category, source_turn=source_turn,
                                          provenance="user_explicit", consent_at=consent_at,
                                          confidence=conf)
        self._enqueue_embedding(memory_id, body)
        return memory_id

    def store_automatic(self, text: str, *, kind: str = "fact") -> str:
        """The ONE implicit write path (v13.24): a fact the extractor pulled
        from the user's own line, saved under the Automatic-memory toggle.
        Provenance 'automatic' + consent timestamp = the toggle's consent;
        the row is page-visible/deletable like any other. Secrets refused."""
        body, category = self._validate(text, kind)
        if looks_like_secret(body):
            raise AuraError("this looks like a password/key/token — secrets are never stored in memory",
                            code=Code.E_SCHEMA_INVALID)
        memory_id = self.store.add_memory(body, kind=category, provenance="automatic",
                                          consent_at=time.time(), confidence=0.9)
        self._enqueue_embedding(memory_id, body)
        return memory_id

    def edit(self, memory_id: str, text: str, *, kind: str | None = None,
             consent: bool = False) -> bool:
        consent_at = self._require_consent(consent)
        current = self.store.get_memory(memory_id)
        if current is None:
            return False
        body, category = self._validate(text, kind or current["kind"] or "fact")
        if looks_like_secret(body):  # v13.26.14: edit must not smuggle secrets past the guard
            raise AuraError("this looks like a password/key/token — secrets are never stored in memory",
                            code=Code.E_SCHEMA_INVALID)
        ok = self.store.update_memory(memory_id, body, category,
                                      provenance="user_explicit", consent_at=consent_at)
        if ok:
            # the text changed: the old vector is a lie now — drop + re-vectorize
            try:
                self.store.delete_memory_embedding(memory_id)
            except Exception:  # noqa: BLE001
                pass
            self._enqueue_embedding(memory_id, body)
        return ok

    def forget(self, memory_id: str, *, consent: bool = False) -> bool:
        consent_at = self._require_consent(consent)
        return self.store.forget(memory_id, consent_at=consent_at)

    def prune(self, days: int) -> int:
        """Forget memories older than `days` (reference port); 0 keeps everything."""
        return self.store.prune_memories(int(days))

    def list(self, *, limit: int = 50) -> list[dict]:
        return self.store.list_memories(limit=max(1, min(int(limit), 300)))

    def search(self, query: str, *, limit: int = 10) -> list[dict]:
        """Hybrid search (v13.24): keyword ranking fused with vector cosine.

        Without a configured embedder (or when it fails) this is exactly the
        old keyword order. With one, semantic hits (cosine >= threshold, even
        with zero shared words) join the keyword hits and the fused score
        orders them; irrelevant + old never beats relevant."""
        needle = (query or "").strip()
        if not needle:
            return []
        lim = max(1, min(int(limit), 50))
        lexical = self.store.search_memories(needle[:200], limit=50)
        candidates: dict[str, dict] = {item["id"]: item for item in lexical}
        cos_scores: dict[str, float] = {}
        vector_live = False
        if self.embedder is not None and self.embedder.configured():
            try:
                qvec = self.embedder.embed_one(needle[:200])
            except Exception:  # noqa: BLE001 — a dead embedder means keyword-only
                qvec = None
            if qvec:
                vector_live = True
                for mid, vec in self.store.all_memory_embeddings(self.embedder.model).items():
                    score = cosine(qvec, vec)
                    if score >= VECTOR_MIN_COSINE:
                        cos_scores[mid] = score
                        if mid not in candidates:
                            item = self.store.get_memory(mid)
                            if item is not None:
                                candidates[mid] = item
        ranked: list[tuple[float, float, dict]] = []
        for item in candidates.values():
            lex = _lexical_score(needle, item.get("text") or "")
            cos = cos_scores.get(item["id"])
            if vector_live:
                combined = 0.65 * max(cos or 0.0, 0.0) + 0.35 * min(lex / 4.0, 1.0)
            else:
                combined = lex
            if lex > 0 or cos is not None:
                ranked.append((-combined, -float(item.get("created_at") or 0), item))
        ranked.sort(key=lambda t: (t[0], t[1]))
        return [item for _neg, _neg_created, item in ranked[:lim]]

    def recall(self, text: str, *, limit: int = 3) -> list[dict]:
        """v7.7 auto-recall: which saved memories are relevant to this line?

        Read-only and conservative: only consented memories are ever recalled —
        explicit user saves (provenance user_explicit) plus automatic-toggle
        saves (provenance automatic), always with a consent timestamp.
        Empty or irrelevant input returns [].

        v13.26.37 (production audit MEM-01): candidates now come FIRST from
        search() — keyword FTS over the WHOLE store, fused with vector
        cosine when an embedder is configured — so an old memory, or one
        phrased differently from the question, is no longer invisible just
        because it fell outside the newest 100 rows or shares no exact word.
        The original word-overlap scan over the newest 100 remains as a
        fallback fill (its char-3-gram re-ranking still helps Bangla
        morphology variants FTS stemming misses), deduped by id. The
        consent/provenance gate is identical in both passes.
        """
        needle = (text or "").strip()
        if not needle:
            return []
        lim = max(1, min(int(limit), 10))
        out: list[dict] = []
        seen: set[str] = set()

        def _take(item: dict) -> bool:
            if item.get("provenance") not in RECALLABLE_PROVENANCE \
                    or not item.get("consent_at"):
                return False
            if item["id"] in seen:
                return False
            seen.add(item["id"])
            out.append({"id": item["id"],
                        "kind": item.get("kind") or "fact",
                        "text": item["text"]})
            return True

        for item in self.search(needle, limit=50):
            if _take(item) and len(out) >= lim:
                return out

        line = needle.casefold()
        words = [w for w in line.split() if len(w) > 2]
        if words:
            line_grams = _char_grams(line)
            best: list[tuple[float, dict]] = []
            for item in self.store.list_memories(limit=100):
                if item["id"] in seen:
                    continue
                if item.get("provenance") not in RECALLABLE_PROVENANCE \
                        or not item.get("consent_at"):
                    continue
                body = (item.get("text") or "").casefold()
                word_hits = sum(1 for w in words if w in body)
                if word_hits > 0:
                    grams = _char_grams(body)
                    jaccard = (len(line_grams & grams) / len(line_grams | grams)
                               if (line_grams or grams) else 0.0)
                    best.append((word_hits + jaccard, item))
            best.sort(key=lambda pair: (-pair[0], -float(pair[1].get("created_at") or 0)))
            for _score, item in best:
                if _take(item) and len(out) >= lim:
                    break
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
