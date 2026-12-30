"""v13.26.37 — production-audit fixes (2026-12-30), each pinned to its bug:

- OCR-01: the 60 s OCR timeout must actually bound the call (the old
  `with ThreadPoolExecutor` shutdown waited for the hung worker).
- SK-01: executable-skill output is capped WHILE the process runs
  (temp-file drain), not sliced after buffering everything in RAM.
- MEM-01: auto-recall searches the whole store (hybrid), not only the
  newest 100 rows with exact-word overlap.
- PERF-01: ensure_builtins skips the full re-scan when the builtin tree
  fingerprint (stat-only) is unchanged; any real change re-scans.
- DIAG-01/SK-02/SK-03/DOC-01/MEM-02 wording+filter pins (frontend source).
- Memory extraction provider failure leaves a WARNING breadcrumb.
"""
from __future__ import annotations

import asyncio
import logging
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

import pytest  # noqa: E402
from myagent.memory.manager import MemoryManager  # noqa: E402
from myagent.perception.ocr import WindowsOcrBackend  # noqa: E402
from myagent.skills.manager import SKILL_OUTPUT_CAP_BYTES, SkillManager, _run_capped  # noqa: E402
from myagent.storage.db import Store, Vault  # noqa: E402


# ── OCR-01 ────────────────────────────────────────────────────────────────

def test_ocr_bounded_timeout_actually_bounds():
    stop = threading.Event()

    async def slow() -> str:
        while not stop.is_set():
            await asyncio.sleep(0.05)
        return "late"

    start = time.monotonic()
    with pytest.raises(TimeoutError):
        WindowsOcrBackend._await_bounded(slow(), timeout=0.3)
    elapsed = time.monotonic() - start
    stop.set()  # let the abandoned worker thread finish cleanly
    assert elapsed < 5, f"timeout did not bound the call ({elapsed:.1f}s)"


def test_ocr_bounded_returns_fast_result():
    async def quick() -> str:
        return "hello ocr"

    assert WindowsOcrBackend._await_bounded(quick(), timeout=5) == "hello ocr"


# ── SK-01 ─────────────────────────────────────────────────────────────────

def test_skill_runner_output_capped_while_running(tmp_path):
    script = (
        "import sys, json\n"
        "sys.stdout.write('x' * 1000000)\n"
        "sys.stdout.write('\\n' + json.dumps({'ok': True, 'result': 1}))\n"
    )
    out = _run_capped([sys.executable, "-c", script], b"{}", timeout=20,
                      env=dict(os.environ), cwd=str(tmp_path))
    assert len(out) <= SKILL_OUTPUT_CAP_BYTES
    last = out.decode("utf-8", "replace").strip().splitlines()[-1]
    import json as _json
    assert _json.loads(last) == {"ok": True, "result": 1}


def test_skill_runner_timeout_still_kills(tmp_path):
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        _run_capped([sys.executable, "-c", "import time; time.sleep(30)"],
                    b"{}", timeout=0.5, env=dict(os.environ), cwd=str(tmp_path))
    assert time.monotonic() - start < 10


# ── MEM-01 ────────────────────────────────────────────────────────────────

def test_recall_finds_memory_beyond_newest_100(tmp_path):
    store = Store(tmp_path / "mem.db", vault=Vault(b"k" * 32))
    mem = MemoryManager(store)
    mem.remember("the zxqv wobblefoot project deadline is Friday", consent=True)
    for i in range(105):
        mem.remember(f"ordinary filler note number {i} about lunch", consent=True)
    hits = mem.recall("zxqv wobblefoot", limit=3)
    assert any("wobblefoot" in h["text"] for h in hits), hits
    # consent gate unchanged: unconsented rows never surface via recall
    store.add_memory("zxqv wobblefoot secret unconsented", kind="fact",
                     provenance="derived", consent_at=None)
    hits = mem.recall("zxqv wobblefoot", limit=3)
    assert all("unconsented" not in h["text"] for h in hits)


# ── PERF-01 ───────────────────────────────────────────────────────────────

GOOD_MD = """---
name: {slug}
title: {title}
description: Demo skill for the fingerprint cache test.
version: 1.0.0
category: research
keywords: [demo]
tools: [search_web, read_page]
---

# {title}

Body for {slug}.
"""


def test_ensure_builtins_fingerprint_cache(tmp_path):
    builtins = tmp_path / "builtin"
    for slug in ("alpha-skill", "beta-skill"):
        d = builtins / slug
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            GOOD_MD.format(slug=slug, title=slug.title()), encoding="utf-8")
    store = Store(tmp_path / "skills.db")
    mgr = SkillManager(store.conn, root=tmp_path / "root",
                       builtin_root=builtins,
                       tool_verbs={"search_web", "read_page"})
    assert mgr.ensure_builtins() == 2

    upserts = {"n": 0}
    real_upsert = mgr.store.upsert_skill

    def counting(rec):
        upserts["n"] += 1
        return real_upsert(rec)

    mgr.store.upsert_skill = counting
    assert mgr.ensure_builtins() == 2
    assert upserts["n"] == 0, "unchanged tree must hit the fingerprint cache"

    md = builtins / "alpha-skill" / "SKILL.md"
    md.write_text(md.read_text(encoding="utf-8") + "\n<!-- tweak -->\n",
                  encoding="utf-8")
    assert mgr.ensure_builtins() == 2
    assert upserts["n"] >= 1, "a changed tree must re-scan"


# ── extraction breadcrumb ─────────────────────────────────────────────────

def test_extraction_provider_failure_logs_warning(caplog):
    from myagent.memory.extract import extract_and_store

    async def boom(messages):
        raise RuntimeError("provider down")

    class DummyManager:
        def store_automatic(self, *a, **k):  # pragma: no cover - never reached
            raise AssertionError("must not store on provider failure")

    with caplog.at_level(logging.WARNING):
        saved = asyncio.run(extract_and_store(
            DummyManager(), boom, "my favourite colour is green",
            {"automatic": True, "categories": ["semantic"]}))
    assert saved == 0
    assert "extraction skipped" in caplog.text


# ── frontend pins (DIAG-01 / SK-02 / SK-03 / DOC-01 / MEM-02) ─────────────

def _src(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_frontend_audit_pins():
    pages = _src("apps/desktop/src/gen1/pages/pages.tsx")
    # SK-03 (.38 correction): Pending is draft-driven (skill_drafts), never
    # a skills-table status filter — .37's pending_approval filter was wrong.
    assert 'if (libFilter === "pending") return false' in pages
    assert 'x.status !== "pending_approval"' not in pages
    assert 'libFilter === "pending" && x.type !== "learned"' not in pages
    # SK-02: History only shows skills that were actually used.
    assert 'libFilter === "history" && !x.last_used' in pages

    backend = _src("apps/desktop/src/bridge/backend.ts")
    # DIAG-01: memory/tools checks follow real probes, not hardcoded ready.
    assert "memoryTotal != null ? 'ready' : 'degraded'" in backend
    assert "health === 'ready' ? 'ready' : 'degraded'" in backend
    assert "id: 'memory', name: 'Memory', status: 'ready'" not in backend

    settings = _src("apps/desktop/src/gen1/pages/settings.tsx")
    # DOC-01: search description matches the hybrid backend.
    assert "keyword-based (SQLite FTS5)" not in settings
    assert "vector similarity when an embedder is configured" in settings
    # MEM-02: hint no longer promises agent task-outcome capture.
    assert "conversations and task outcomes" not in settings


def test_runtime_comment_and_matrix_banner():
    runtime = _src("runtime/myagent/runtime.py")
    assert "the five high-impact CONFIRM" not in runtime
    matrix = _src("FEATURE_COMPLETION_MATRIX.md")
    assert "Archived snapshot" in matrix
