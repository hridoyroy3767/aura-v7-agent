"""v13.24 — semantic ("meaning-based") memory search vectors.

One embedder: the user's existing Gemini key (the same key chat/voice already
use, resolved the same way the providers resolve it — GEMINI_API_KEY env,
AURA_PROVIDER_KEY fallback). Vectors are computed with
``gemini-embedding-001`` at 768 dims and stored vault-sealed next to the
memory text (storage/db.py ``memory_embeddings``).

Fail-soft everywhere, by design: no key, no network, malformed reply — every
entry point returns None/empty and the caller falls back to keyword search.
A vector failure must never break a save, a reply, or a search.
"""
from __future__ import annotations

import math
import os
import queue
import threading

from ..net import https_post_json

EMBED_MODEL = "gemini-embedding-001"
EMBED_DIMS = 768
_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models/"


def resolve_api_key() -> str:
    """The same resolution the chat providers use (router.py): the sidecar
    environment carries the key the user saved in Settings, so embeddings
    need no second credential surface."""
    return (os.environ.get("GEMINI_API_KEY")
            or os.environ.get("AURA_PROVIDER_KEY")
            or os.environ.get("GOOGLE_API_KEY") or "").strip()


def normalize(values) -> list[float] | None:
    """Unit-normalize one raw embedding; None when unusable (empty/zero)."""
    try:
        vec = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    if not vec or any(math.isnan(v) or math.isinf(v) for v in vec):
        return None
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0:
        return None
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity; 0.0 for mismatched/empty vectors (never raises)."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (na * nb)


class GeminiEmbedder:
    """Remote embeddings over the one configured Gemini key. Sync HTTP —
    callers that must not block (the write path) go through EmbeddingWorker;
    the search path calls embed_one with a bounded timeout and falls back."""

    model = EMBED_MODEL

    def __init__(self, api_key: str | None = None, timeout: float = 8.0):
        self._api_key = api_key
        self.timeout = timeout

    def configured(self) -> bool:
        return bool(self._api_key or resolve_api_key())

    def _request(self, url: str, payload: dict) -> dict | None:
        key = self._api_key or resolve_api_key()
        if not key:
            return None
        try:
            return https_post_json(url, {"x-goog-api-key": key}, payload, self.timeout)
        except Exception:  # noqa: BLE001 — vectors are best-effort, always
            return None

    @staticmethod
    def _one_request(text: str) -> dict:
        return {"model": f"models/{EMBED_MODEL}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": EMBED_DIMS}

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        """Embed a batch (already-normalized vectors) or None when unavailable."""
        clean = [t for t in texts if t and t.strip()]
        if not clean or not self.configured():
            return None
        if len(clean) == 1:
            reply = self._request(f"{_API_BASE}{EMBED_MODEL}:embedContent",
                                  self._one_request(clean[0]))
            values = ((reply or {}).get("embedding") or {}).get("values")
            vec = normalize(values) if values else None
            return [vec] if vec else None
        reply = self._request(f"{_API_BASE}{EMBED_MODEL}:batchEmbedContents",
                              {"requests": [self._one_request(t) for t in clean]})
        rows = (reply or {}).get("embeddings") or []
        out: list[list[float]] = []
        for row in rows:
            vec = normalize((row or {}).get("values"))
            if vec is None:
                return None  # a partial batch is worse than none: stay honest
            out.append(vec)
        return out if len(out) == len(clean) else None

    def embed_one(self, text: str) -> list[float] | None:
        vecs = self.embed([text])
        return vecs[0] if vecs else None


def make_embedder() -> GeminiEmbedder:
    return GeminiEmbedder()


class EmbeddingWorker:
    """Background drain for the write path: save first, vectorize after.

    A memory is searchable by keywords the instant it lands; its vector
    follows a moment later on a daemon thread. Queue full / embedder down /
    thread dead — all silently dropped (the memory itself is never at risk).
    """

    def __init__(self, store, embedder, *, batch: int = 20):
        self.store = store
        self.embedder = embedder
        self.batch = max(1, batch)
        self._queue: queue.Queue = queue.Queue(maxsize=1024)
        self._thread: threading.Thread | None = None

    def enqueue(self, memory_id: str, text: str) -> None:
        if not self.embedder.configured():
            return
        try:
            self._queue.put_nowait((memory_id, text))
        except queue.Full:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="memory-embedder",
                                            daemon=True)
            self._thread.start()

    def pending(self) -> int:
        return self._queue.qsize()

    def _process(self, items: list[tuple[str, str]]) -> None:
        try:
            vecs = self.embedder.embed([t for _mid, t in items])
            if not vecs:
                return
            for (memory_id, _text), vec in zip(items, vecs):
                try:
                    self.store.set_memory_embedding(memory_id, self.embedder.model, vec)
                except Exception:  # noqa: BLE001 — one bad row never kills the drain
                    continue
        except Exception:  # noqa: BLE001 — the worker must never surface an error
            return

    def _drain_batch(self) -> list[tuple[str, str]]:
        items: list[tuple[str, str]] = []
        while len(items) < self.batch:
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return items

    def drain_now(self) -> int:
        """Synchronously process everything queued (tests, backfill seams)."""
        done = 0
        while True:
            items = self._drain_batch()
            if not items:
                return done
            self._process(items)
            done += len(items)

    def _run(self) -> None:
        while True:
            try:
                first = self._queue.get()
            except Exception:  # noqa: BLE001
                return
            items = [first]
            while len(items) < self.batch:
                try:
                    items.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            self._process(items)
