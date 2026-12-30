"""v13.26.38 — second production audit residuals, each pinned:

- BUG-02/SK-01: skill output hard byte-limit enforced WHILE running
  (pipe pumps + kill), bounding disk as well as RAM; stderr flood too.
- BUG-03/OCR-01: ONE shared bounded OCR worker for every path (the old
  off-loop asyncio.run branch had no timeout; per-call pools leaked a
  thread per hung call). Queued calls cancel on timeout.
- BUG-06/UIA-01: COM servercall-rejected (0x8001010D) calls retry;
  other errors never retry.
- BUG-04/SK-02: list_skills carries recent_history for used skills so the
  History tab shows real execution records.
- BUG-01/SK-03, BUG-05 theme, DOC-01 README: frontend source pins.
"""
from __future__ import annotations

import asyncio
import os
import pathlib
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

import pytest  # noqa: E402
from myagent.perception.ocr import WindowsOcrBackend  # noqa: E402
from myagent.skills.manager import SkillManager, _SkillOutputLimit, _run_capped  # noqa: E402
from myagent.storage.db import Store  # noqa: E402
from myagent.tools.windows_uia import _call_uia_retry, _is_servercall_rejected  # noqa: E402


# ── BUG-02: hard output limit while running ───────────────────────────────

def test_skill_stdout_flood_hits_hard_limit(tmp_path):
    script = "import sys; sys.stdout.write('x' * 5000000); sys.stdout.flush()"
    start = time.monotonic()
    with pytest.raises(_SkillOutputLimit):
        _run_capped([sys.executable, "-c", script], b"{}", timeout=30,
                    env=dict(os.environ), cwd=str(tmp_path),
                    hard_limit=1_000_000)
    assert time.monotonic() - start < 20


def test_skill_stderr_flood_hits_hard_limit(tmp_path):
    script = ("import sys, time; sys.stderr.write('e' * 5000000);"
              " sys.stderr.flush(); time.sleep(30)")
    with pytest.raises(_SkillOutputLimit):
        _run_capped([sys.executable, "-c", script], b"{}", timeout=30,
                    env=dict(os.environ), cwd=str(tmp_path),
                    hard_limit=1_000_000)


# ── BUG-03: shared bounded OCR worker ─────────────────────────────────────

def test_ocr_shared_worker_bounds_and_recovers():
    stop = threading.Event()

    async def slow() -> str:
        while not stop.is_set():
            await asyncio.sleep(0.05)
        return "late"

    async def quick() -> str:
        return "ok"

    try:
        with pytest.raises(TimeoutError):
            WindowsOcrBackend._await_bounded(slow(), timeout=0.3)
        # worker still busy with `slow`: a queued call times out on ITS OWN
        # bound (and is cancelled from the queue) instead of hanging forever
        with pytest.raises(TimeoutError):
            WindowsOcrBackend._await_bounded(quick(), timeout=0.3)
    finally:
        stop.set()
    # worker drained → the shared pool serves again
    assert WindowsOcrBackend._await_bounded(quick(), timeout=5) == "ok"


def test_ocr_every_path_uses_bounded_worker():
    src = (ROOT / "runtime/myagent/perception/ocr.py").read_text(encoding="utf-8")
    assert "lambda: self._recognize(png)" in src  # factory form (.39)
    assert src.count("submit(_runner)") == 1  # the one bounded-worker submit (.39)
    assert "_OCR_POOL" in src


# ── BUG-06: UIA COM retry ─────────────────────────────────────────────────

class _FakeComRejected(Exception):
    hresult = 0x8001010D - 2**32  # RPC_E_SERVERCALL_REJECTED, signed


def test_uia_retry_recovers_from_servercall_rejected():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _FakeComRejected("call rejected")
        return "windows"

    assert _call_uia_retry(flaky, attempts=3, delay=0) == "windows"
    assert calls["n"] == 3


def test_uia_retry_never_retries_other_errors():
    calls = {"n": 0}

    def broken():
        calls["n"] += 1
        raise ValueError("no window")

    with pytest.raises(ValueError):
        _call_uia_retry(broken, attempts=3, delay=0)
    assert calls["n"] == 1
    assert _is_servercall_rejected(_FakeComRejected()) is True
    assert _is_servercall_rejected(ValueError("x")) is False


def test_uia_retry_gives_up_after_attempts():
    calls = {"n": 0}

    def always():
        calls["n"] += 1
        raise _FakeComRejected("rejected: 0x8001010d")

    with pytest.raises(_FakeComRejected):
        _call_uia_retry(always, attempts=3, delay=0)
    assert calls["n"] == 3


# ── BUG-04: list_skills recent_history ────────────────────────────────────

def test_list_skills_carries_recent_history_for_used_skills(tmp_path):
    md = """---
name: {slug}
title: {slug}
description: Demo.
version: 1.0.0
category: research
keywords: [demo]
tools: [search_web, read_page]
---

Body.
"""
    builtins = tmp_path / "builtin"
    for slug in ("used-skill", "fresh-skill"):
        d = builtins / slug
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(md.format(slug=slug), encoding="utf-8")
    store = Store(tmp_path / "skills.db")
    mgr = SkillManager(store.conn, root=tmp_path / "root", builtin_root=builtins,
                       tool_verbs={"search_web", "read_page"})
    assert mgr.ensure_builtins() == 2
    by_name = {s["name"]: s for s in mgr.list_skills()["skills"]}
    used = by_name["used-skill"]
    hist_id = mgr.store.begin_history(used["id"], None)
    mgr.store.finish_history(hist_id, True, result_summary="done",
                               tools_used=["search_web"])
    mgr.store.bump_usage(used["id"], True)

    by_name = {s["name"]: s for s in mgr.list_skills()["skills"]}
    hist = by_name["used-skill"].get("recent_history") or []
    assert len(hist) == 1
    assert hist[0]["execution_status"] == "completed"
    assert hist[0]["tools_used"] == ["search_web"]
    assert "recent_history" not in by_name["fresh-skill"]


# ── BUG-01 / BUG-05 / DOC-01 frontend pins ────────────────────────────────

def test_audit2_frontend_pins():
    pages = (ROOT / "apps/desktop/src/gen1/pages/pages.tsx").read_text(encoding="utf-8")
    assert 'if (libFilter === "pending") return false' in pages
    assert "historyRows" in pages and "Execution history" in pages
    assert "sk-drafts-panel\")?.scrollIntoView" in pages

    css = (ROOT / "apps/desktop/src/gen1/styles.css").read_text(encoding="utf-8")
    assert "--accent:#e8863a" in css  # copper replaces the old cyan accent
    assert "#84dddf" not in css
    assert "rgba(124,58,237" not in css  # violet tab gradient gone
    dash = (ROOT / "apps/desktop/src/gen1/components/dashboard.tsx").read_text(encoding="utf-8")
    assert "#84dddf" not in dash

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Verification status (v13.26.44)" in readme
    assert "v13.26.1" not in readme
    assert "measured audio arousal" in readme
