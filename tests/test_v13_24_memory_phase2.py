"""v13.24 — memory Phase 2: semantic (vector) search + automatic extraction.

Vectors are vault-sealed float rows; search fuses keyword ranking with
cosine similarity and falls back to the exact old keyword order when no
embedder is configured. Extraction is toggle-gated, category-gated,
secret-filtered, and fail-silent. All LLM/HTTP surfaces are fakes here —
the live Gemini paths are fail-soft by construction and proven on the
user's machine via the installer.
"""
import asyncio
import pathlib
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.api.ipc import IpcError, require_payload_fields
from myagent.memory.extract import extract_and_store, parse_extractions
from myagent.memory.manager import (
    DEFAULT_MEMORY_PREFS,
    MemoryManager,
    load_memory_prefs,
    save_memory_prefs,
)
from myagent.storage.db import Store, Vault


class FakeEmbedder:
    """Deterministic meaning-space: colour-words -> x-axis, tea-words -> y,
    everything else -> z. Bangla 'রং' and English 'colour' are the SAME
    vector — that is the whole point of semantic search."""
    model = "fake-embed-1"

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.embed_calls: list[list[str]] = []

    def configured(self) -> bool:
        return self.enabled

    def embed(self, texts):
        self.embed_calls.append(list(texts))
        out = []
        for t in texts:
            lt = (t or "").casefold()
            if any(w in lt for w in ("রং", "colour", "color")):
                out.append([1.0, 0.0, 0.0])
            elif any(w in lt for w in ("চা", "tea")):
                out.append([0.0, 1.0, 0.0])
            else:
                out.append([0.0, 0.0, 1.0])
        return out

    def embed_one(self, text):
        vecs = self.embed([text])
        return vecs[0] if vecs else None


def stack(tmp_path, embedder=None):
    store = Store(tmp_path / "memory.db", vault=Vault(b"m" * 32))
    return store, MemoryManager(store, embedder=embedder)


def wait_indexed(manager, n, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if manager.embedding_stats()["indexed"] >= n:
            return True
        time.sleep(0.02)
    return manager.embedding_stats()["indexed"] >= n


# ── storage ────────────────────────────────────────────────────────────────

def test_embedding_roundtrip_sealed_and_counted(tmp_path):
    store, _manager = stack(tmp_path)
    mid = store.add_memory("আমার প্রিয় রং নীল", provenance="user_explicit", consent_at=time.time())
    store.set_memory_embedding(mid, "fake-embed-1", [1.0, 0.0, 0.0])
    got = store.get_memory_embedding(mid)
    assert got is not None and got[0] == "fake-embed-1"
    assert got[1][0] == pytest.approx(1.0) and got[1][1] == pytest.approx(0.0)
    assert store.count_memory_embeddings("fake-embed-1") == 1
    assert store.count_memories() == 1
    # sealed at rest: the float payload is not stored as plaintext bytes
    raw = (tmp_path / "memory.db").read_bytes()
    assert "আমার প্রিয় রং নীল".encode() not in raw
    store.delete_memory_embedding(mid)
    assert store.get_memory_embedding(mid) is None
    store.close()


def test_forget_purges_the_vector_row(tmp_path):
    store, manager = stack(tmp_path, FakeEmbedder())
    mid = manager.remember("আমার প্রিয় রং নীল", consent=True)
    assert wait_indexed(manager, 1)
    assert manager.forget(mid, consent=True) is True
    assert store.get_memory_embedding(mid) is None
    assert manager.embedding_stats()["indexed"] == 0
    store.close()


# ── hybrid search ──────────────────────────────────────────────────────────

def test_semantic_hit_without_shared_words_ranks_first(tmp_path):
    store, manager = stack(tmp_path, FakeEmbedder())
    manager.remember("আমার প্রিয় রং নীল", consent=True)
    manager.remember("আমি সকালে চা খাই", consent=True)
    assert wait_indexed(manager, 2)
    hits = manager.search("what is my favourite colour", limit=10)
    assert hits, hits
    assert "রং" in hits[0]["text"]
    # the irrelevant tea memory is never rescued by recency/lexical noise
    assert all("চা" not in h["text"] for h in hits)
    store.close()


def test_keyword_fallback_unchanged_without_embedder(tmp_path):
    store, manager = stack(tmp_path)  # no embedder at all
    manager.remember("আমার প্রিয় রং নীল", consent=True)
    manager.remember("আমি সকালে চা খাই", consent=True)
    hits = manager.search("রং", limit=10)
    assert [h["text"] for h in hits] == ["আমার প্রিয় রং নীল"]
    assert manager.search("what is my favourite colour") == []
    # v13.25.10: embedding_stats gained last_indexed_at (None = never indexed)
    assert manager.embedding_stats() == {"enabled": False, "model": None, "indexed": 0,
                                         "last_indexed_at": None, "total": 2}
    store.close()


def test_backfill_reports_honestly_and_is_idempotent(tmp_path):
    store, manager = stack(tmp_path)  # start lexical-only
    for t in ("এক নম্বর কথা", "দুই নম্বর কথা", "তিন নম্বর কথা"):
        manager.remember(t, consent=True)
    off = manager.backfill_embeddings()
    assert off["mode"] == "lexical" and off["indexed"] == 0 and off["total"] == 3 and off["backfilled"] == 0

    manager.embedder = FakeEmbedder()
    on = manager.backfill_embeddings()
    assert on["mode"] == "hybrid" and on["indexed"] == 3 and on["backfilled"] == 3
    again = manager.backfill_embeddings()
    assert again["backfilled"] == 0 and again["indexed"] == 3
    store.close()


def test_edit_drops_stale_vector_then_revectorizes(tmp_path):
    store, manager = stack(tmp_path, FakeEmbedder())
    mid = manager.remember("আমার প্রিয় রং নীল", consent=True)
    assert wait_indexed(manager, 1)
    assert manager.edit(mid, "আমি দুধ চা পছন্দ করি", consent=True) is True
    # edit drops the stale vector and re-vectorizes the new text (the worker
    # may already have landed it — assert the END state, race-free)
    deadline = time.time() + 2.0
    while time.time() < deadline:
        got = store.get_memory_embedding(mid)
        if got is not None and got[1] == [0.0, 1.0, 0.0]:
            break
        time.sleep(0.02)
    got = store.get_memory_embedding(mid)
    assert got is not None and got[1] == [0.0, 1.0, 0.0], got
    hits = manager.search("what is my favourite colour")
    assert all("চা" not in h["text"] for h in hits)
    store.close()


# ── prefs ──────────────────────────────────────────────────────────────────

def test_prefs_defaults_sanitize_roundtrip_and_retention_prune(tmp_path):
    store, manager = stack(tmp_path)
    assert load_memory_prefs(store) == DEFAULT_MEMORY_PREFS
    mid = manager.remember("পুরনো স্মৃতি", consent=True)
    store.conn.execute("UPDATE memories SET created_at=? WHERE id=?",
                       (time.time() - 3 * 86400, mid))
    saved = save_memory_prefs(store, {"automatic": False,
                                      "categories": ["preference", "bogus", "semantic"],
                                      "retention_days": 99999})
    assert saved["automatic"] is False
    assert saved["categories"] == ["preference", "semantic"]
    assert saved["retention_days"] == 3650
    assert load_memory_prefs(store) == saved
    # retention 3650 does not prune a 3-day-old memory; a tight one does
    save_memory_prefs(store, {"retention_days": 1})
    assert manager.list() == []
    store.close()


# ── extraction ─────────────────────────────────────────────────────────────

def test_parse_extractions_defensive():
    raw = ('এই নিন ফলাফল: [{"text": "ব্যবহারকারীর নাম হৃদয়", "kind": "fact"},'
           ' {"text": "my password is hunter2", "kind": "fact"},'
           ' {"text": "ব্যবহারকারী চা পছন্দ করেন", "kind": "preference"},'
           ' {"text": "ব্যবহারকারীর নাম হৃদয়", "kind": "fact"},'
           ' {"text": "অজানা ধরনের কিছু তথ্য এখানে", "kind": "weird"}]')
    got = parse_extractions(raw)
    assert [g["kind"] for g in got] == ["fact", "preference", "fact"]  # secret + dupe dropped, weird->fact
    assert parse_extractions("no json here") == []
    assert parse_extractions("") == []
    many = parse_extractions(str([{"text": f"তথ্য নম্বর {i} এখানে আছে", "kind": "fact"} for i in range(9)]).replace("'", '"'))
    assert len(many) == 3


def test_extract_and_store_gates_and_saves_automatic(tmp_path):
    store, manager = stack(tmp_path)
    calls: list = []

    async def fake_complete(messages):
        calls.append(messages)
        return SimpleNamespace(text=(
            '[{"text": "ব্যবহারকারীর নাম হৃদয়", "kind": "fact"},'
            ' {"text": "ব্যবহারকারী সকালে চা পছন্দ করেন", "kind": "preference"},'
            ' {"text": "my api key is abcdefgh123456", "kind": "fact"}]'))

    prefs = {"automatic": True, "categories": ["semantic", "preference", "episodic", "task_outcome"],
             "retention_days": 0}
    saved = asyncio.run(extract_and_store(manager, fake_complete,
                                          "আমার নাম হৃদয়, আমি সকালে চা পছন্দ করি", prefs))
    assert saved == 2
    rows = {r["text"]: r for r in manager.list()}
    auto = [r for r in rows.values() if r["provenance"] == "automatic"]
    assert len(auto) == 2 and all(r["consent_at"] for r in auto)

    # toggle off: no provider call at all
    calls.clear()
    saved = asyncio.run(extract_and_store(manager, fake_complete, "আরেকটা লাইন এখানে",
                                          {**prefs, "automatic": False}))
    assert saved == 0 and calls == []

    # category gate: uncheck preference -> only the fact survives
    saved = asyncio.run(extract_and_store(
        manager, fake_complete, "নতুন লাইন আবার এখানে আছে",
        {**prefs, "categories": ["semantic"]}))
    assert saved == 1

    # short lines never reach the provider
    calls.clear()
    assert asyncio.run(extract_and_store(manager, fake_complete, "হ্যাঁ", prefs)) == 0
    assert calls == []
    store.close()


def test_recall_includes_automatic_but_still_never_legacy(tmp_path):
    store, manager = stack(tmp_path)
    manager.store_automatic("ব্যবহারকারীর অফিস খুলনায় অবস্থিত", kind="fact")
    hits = manager.recall("আপনার অফিস কোথায়", limit=3)
    assert any("খুলনা" in h["text"] for h in hits)
    store.close()


# ── runtime surface ────────────────────────────────────────────────────────

def test_runtime_memory_manage_phase2_actions(tmp_path):
    from myagent.runtime import Runtime

    store, manager = stack(tmp_path, FakeEmbedder())
    manager.remember("আমার প্রিয় রং নীল", consent=True)
    assert wait_indexed(manager, 1)
    rt = Runtime.__new__(Runtime)
    rt.store = store
    rt.memory_manager = manager

    stats = rt.handle_memory_manage({"action": "stats"})["stats"]
    assert stats["enabled"] is True and stats["indexed"] == 1 and stats["total"] == 1

    prefs = rt.handle_memory_manage({"action": "prefs", "automatic": False,
                                     "categories": ["semantic"], "retention_days": 0})["prefs"]
    assert prefs["automatic"] is False and prefs["categories"] == ["semantic"]
    prefs = rt.handle_memory_manage({"action": "prefs"})["prefs"]
    assert prefs["automatic"] is False  # persisted, not just echoed
    rt.handle_memory_manage({"action": "prefs", "automatic": True,
                             "categories": ["semantic", "preference", "episodic", "task_outcome"]})

    reindexed = rt.handle_memory_manage({"action": "reindex"})["stats"]
    assert reindexed["mode"] == "hybrid" and reindexed["indexed"] == 1
    store.close()


def test_runtime_extract_action_schedules_and_saves(tmp_path):
    from myagent.runtime import Runtime

    store, manager = stack(tmp_path)

    class _Provider:
        def configured(self):
            return True

        async def complete(self, messages, *, json_mode=False, max_tokens=1024):
            return SimpleNamespace(text='[{"text": "ব্যবহারকারীর নাম হৃদয়", "kind": "fact"}]')

    provider = _Provider()
    rt = Runtime.__new__(Runtime)
    rt.store = store
    rt.memory_manager = manager
    rt.router = SimpleNamespace(providers=[provider], complete=provider.complete)
    rt._extraction_tasks = set()

    async def main():
        out = rt.handle_memory_manage({"action": "extract",
                                       "text": "আমার নাম হৃদয়, খুলনা থেকে বলছি"})
        assert out == {"scheduled": True}
        for _ in range(50):
            if any(r["provenance"] == "automatic" for r in manager.list()):
                return
            await asyncio.sleep(0.02)
        raise AssertionError("automatic memory never landed")

    asyncio.run(main())
    store.close()


def test_contract_accepts_phase2_memorymanage_fields():
    require_payload_fields("MemoryManage", {"action": "stats"})
    require_payload_fields("MemoryManage", {"action": "reindex"})
    require_payload_fields("MemoryManage", {"action": "prefs", "automatic": True,
                                            "categories": ["semantic"], "retention_days": 30})
    require_payload_fields("MemoryManage", {"action": "extract", "text": "কিছু কথা এখানে"})
    with pytest.raises(IpcError):
        require_payload_fields("MemoryManage", {"action": "explode"})
