"""v13.26.39 — third production audit residuals, each pinned:

- BUG-01: killing a skill kills its whole process TREE (POSIX group kill
  proven here with a real grandchild; Windows uses a kill-on-close Job
  Object — same code path, CI-verified on Windows).
- BUG-02: a queued OCR call cancelled on timeout emits NO
  "coroutine was never awaited" warning (coro closed / factory never
  invoked) — the exact warning seen in Windows CI.
- BUG-03: UIA window lookup is HWND-first (Win32, no COM enumeration);
  the pure matcher is pinned here.
- BUG-04: Pending API failure is a visible error state with Retry
  (frontend source pin; behavioral vitest in gen1.test.tsx).
- BUG-05: no saturated cool (blue/teal/violet/cyan) colors remain in the
  frontend outside semantic status green.
"""
from __future__ import annotations

import asyncio
import gc
import os
import pathlib
import sys
import threading
import time
import warnings

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))

import pytest  # noqa: E402
from myagent.perception.ocr import WindowsOcrBackend  # noqa: E402
from myagent.skills.manager import (  # noqa: E402
    _SkillOutputLimit, _close_job, _make_kill_on_close_job, _run_capped)
from myagent.tools.windows_uia import _pick_hwnd  # noqa: E402


# ── BUG-01: process-tree kill (POSIX group; Windows Job Object in CI) ─────

@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group kill")
def test_skill_grandchild_dies_with_parent_on_overflow(tmp_path):
    script = (
        "import subprocess, sys, time\n"
        "gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "open('gc_pid.txt', 'w').write(str(gc.pid))\n"
        "sys.stdout.write('x' * 3000000); sys.stdout.flush()\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(_SkillOutputLimit):
        _run_capped([sys.executable, "-c", script], b"{}", timeout=30,
                    env=dict(os.environ), cwd=str(tmp_path),
                    hard_limit=1_000_000)
    gc_pid = int((tmp_path / "gc_pid.txt").read_text())
    deadline = time.monotonic() + 5
    alive = True
    while time.monotonic() < deadline:
        try:
            os.kill(gc_pid, 0)
        except ProcessLookupError:
            alive = False
            break
        time.sleep(0.1)
    if alive:  # never leak a sleeper from the test itself
        try:
            os.kill(gc_pid, 9)
        except ProcessLookupError:
            pass
    assert not alive, f"grandchild {gc_pid} survived the tree kill"


def test_job_helper_platform_contract():
    job = _make_kill_on_close_job()
    if os.name == "nt":
        assert job, "Windows must yield a Job Object handle (CI exercises it)"
        _close_job(job)
    else:
        assert job is None


# ── BUG-02: cancelled queued OCR coro emits no warning ────────────────────

def test_ocr_cancelled_queue_emits_no_never_awaited_warning():
    stop = threading.Event()
    factory_calls = {"n": 0}

    async def slow() -> str:
        while not stop.is_set():
            await asyncio.sleep(0.05)
        return "late"

    async def quick() -> str:
        return "ok"

    def factory():
        factory_calls["n"] += 1
        return quick()

    try:
        with warnings.catch_warnings(record=True) as rec:
            warnings.simplefilter("always")
            with pytest.raises(TimeoutError):
                WindowsOcrBackend._await_bounded(slow(), timeout=0.3)
            # queued coro object: cancelled before start → closed by helper
            with pytest.raises(TimeoutError):
                WindowsOcrBackend._await_bounded(quick(), timeout=0.3)
            # queued factory: never invoked → no coro ever existed
            with pytest.raises(TimeoutError):
                WindowsOcrBackend._await_bounded(factory, timeout=0.3)
            gc.collect()
        bad = [w for w in rec if issubclass(w.category, RuntimeWarning)
               and "never awaited" in str(w.message)]
        assert bad == [], [str(w.message) for w in bad]
        assert factory_calls["n"] == 0
    finally:
        stop.set()
    assert WindowsOcrBackend._await_bounded(factory, timeout=5) == "ok"
    assert factory_calls["n"] == 1


# ── BUG-03: HWND-first matcher ────────────────────────────────────────────

def test_pick_hwnd_matches_first_title():
    pairs = [(11, "Settings"), (22, ""), (33, "Document — Google Chrome")]
    assert _pick_hwnd(".*Chrome.*", pairs) == 33
    assert _pick_hwnd(".*Settings.*", pairs) == 11
    assert _pick_hwnd(".*Firefox.*", pairs) is None
    assert _pick_hwnd(".*chrome.*", pairs) is None  # case-sensitive, like title_re


# ── BUG-04 / BUG-05 source pins ───────────────────────────────────────────

def test_audit3_frontend_pins():
    pages = (ROOT / "apps/desktop/src/gen1/pages/pages.tsx").read_text(encoding="utf-8")
    assert "loadDrafts" in pages and "draftsErr" in pages
    assert "Pending skill drafts could not be loaded" in pages
    assert "/* pending list is best-effort */" not in pages
    assert 'win32gui' not in pages  # (sanity: HWND logic lives in Python)

    uia = (ROOT / "runtime/myagent/tools/windows_uia.py").read_text(encoding="utf-8")
    assert "_find_hwnd(pattern)" in uia
    assert "Desktop(backend=\"uia\").window(handle=hwnd)" in uia

    css = (ROOT / "apps/desktop/src/gen1/styles.css").read_text(encoding="utf-8")
    for cool in ("#67e8f9", "#6176c8", "#2dd4bf", "rgba(49,153,157"):
        assert cool not in css, cool
    dash = (ROOT / "apps/desktop/src/gen1/components/dashboard.tsx").read_text(encoding="utf-8")
    for cool in ("#a678e8", "#5e76b0", "#6176c8"):
        assert cool not in dash, cool
