"""v13.10 — the user's runtime-3.log (2026-12-24) audit: every real failure pinned here.

What the log showed on the installed build:
  * `RuntimeWarning: coroutine 'WindowsOcrBackend._recognize' was never awaited`
    ×3 — "স্ক্রিনে কী লেখা আছে" ALWAYS returned empty text, because the packaged
    runtime dispatches ops on its own asyncio loop and `asyncio.run()` inside a
    running loop raises BEFORE the coroutine is awaited;
  * six runtime restarts in a row + one 51 s ToolInvoke — the SYNCHRONOUS
    executor ran on the IPC event-loop thread, so a slow tool froze every other
    request (health probes included) and the shell restarted a healthy engine;
  * "degraded=whatsapp: whatsapp backend not configured (needs WHATSAPP_TOKEN…)"
    on EVERY start — an optional backend nobody asked for reported as broken.

Each test below reproduces the field failure directly.
"""
import asyncio
import json
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.perception.ocr import WindowsOcrBackend  # noqa: E402
from myagent.tools.executor import Executor  # noqa: E402


# ── 1. OCR must work INSIDE a running event loop (the exact field failure) ──

def test_ocr_read_inside_a_running_event_loop_returns_the_text(monkeypatch):
    backend = WindowsOcrBackend()

    async def fake_recognize(png: bytes) -> str:      # what winsdk would do
        return "hello from the screen"

    monkeypatch.setattr(WindowsOcrBackend, "_recognize", staticmethod(fake_recognize))
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "winsdk":
            return object()
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    async def inside_the_runtime_loop():
        # the packaged runtime runs every op on ITS OWN loop — calling read()
        # here used to raise RuntimeError("asyncio.run() cannot be called from
        # a running event loop") and the coroutine died un-awaited
        return backend.read(b"png-bytes")

    assert asyncio.run(inside_the_runtime_loop()) == "hello from the screen"


def test_ocr_read_outside_any_loop_still_works(monkeypatch):
    backend = WindowsOcrBackend()

    async def fake_recognize(png: bytes) -> str:
        return "plain call"

    monkeypatch.setattr(WindowsOcrBackend, "_recognize", staticmethod(fake_recognize))
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "winsdk":
            return object()
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert backend.read(b"png") == "plain call"        # tests/scripts path unchanged


# ── 2. screenshot replies are honest: no text vs broken OCR ──────────────────

def _capture_with_fake_ocr(monkeypatch, tmp_path, reader):
    from myagent.tools.screen import ScreenCapture

    class FakeFrames:
        def grab(self):
            return b"\xff\xff\xff" * 4, 2, 2      # the v13.5 test pattern

    ex = Executor(screen=ScreenCapture(backend=FakeFrames(), home=tmp_path))
    ex.ocr = reader
    return ex


def test_screenshot_with_ocr_text_says_so(monkeypatch, tmp_path):
    class Reader:
        def read(self, png):
            return "invoice total 42"

    ex = _capture_with_fake_ocr(monkeypatch, tmp_path, Reader())
    out = ex.execute("take_screenshot", {})
    assert out.data["text"] == "invoice total 42"
    assert "below" in out.data["message"]


def test_screenshot_with_no_readable_text_says_that_plainly(monkeypatch, tmp_path):
    class Reader:
        def read(self, png):
            return "   "

    ex = _capture_with_fake_ocr(monkeypatch, tmp_path, Reader())
    out = ex.execute("take_screenshot", {})
    assert "no readable text" in out.data["message"].lower()
    assert "text" not in out.data


def test_screenshot_with_broken_ocr_names_the_failure_not_silence(monkeypatch, tmp_path):
    class Reader:
        def read(self, png):
            raise RuntimeError("winsdk exploded")

    ex = _capture_with_fake_ocr(monkeypatch, tmp_path, Reader())
    out = ex.execute("take_screenshot", {})
    assert "could not be read" in out.data["message"]
    assert "winsdk exploded" in out.data["message"]      # the real reason travels


# ── 3. a slow tool must not freeze the rest of the engine ───────────────────

def test_a_slow_tool_does_not_starve_the_event_loop(monkeypatch, tmp_path):
    from myagent.policy.policy import PolicyEngine
    from myagent.providers.router import FixtureProvider, Router
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault

    docs = tmp_path / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp_path / "plan.json"
    # a real R1 step so the (slow) executor actually runs — take_screenshot is
    # ALLOW, no approval card, and execute() is patched to be slow below
    fix.write_text(json.dumps({"text": json.dumps(
        {"steps": [{"verb": "take_screenshot", "args": {}}], "question": None}), "model": "recorded"}),
        encoding="utf-8")
    store = Store(tmp_path / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    rt = Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                 executor=Executor(engine=eng, trash_dir=tmp_path / "trash"))

    class SlowExecutor(Executor):
        def execute(self, verb, args, approval=None):
            time.sleep(1.2)                               # a vision click, a slow provider…
            return super().execute(verb, args, approval=approval)

    rt.executor = SlowExecutor(engine=eng, trash_dir=tmp_path / "trash")

    async def scenario():
        order = []

        async def slow():
            await rt.handle_command("write about anything")
            order.append("slow-finished")

        async def fast():
            await asyncio.sleep(0.1)                      # while the slow one runs
            rt.health(deep=False)                         # must answer NOW, not in 1.2 s
            order.append("health-answered")

        t0 = time.perf_counter()
        await asyncio.gather(slow(), fast())
        return order, time.perf_counter() - t0

    order, elapsed = asyncio.run(scenario())
    assert order[0] == "health-answered", "health starved behind the slow tool — the restart-storm bug is back"
    assert order[-1] == "slow-finished"


# ── 4. optional-not-configured is not "degraded" ─────────────────────────────

def test_unconfigured_whatsapp_is_optional_not_degraded(monkeypatch):
    from myagent.wiring import WiringReport, build_executor

    monkeypatch.delenv("WHATSAPP_TOKEN", raising=False)
    monkeypatch.delenv("WHATSAPP_PHONE_NUMBER_ID", raising=False)
    ex, report = build_executor(engine=object())
    assert report.whatsapp is False
    assert not any(d.startswith("whatsapp") for d in report.degraded), \
        "an unconfigured optional backend must not read as degraded"
    assert any("whatsapp" in o for o in report.optional)
    text = report.summary()
    assert "optional (not configured)" in text and "whatsapp" in text


def test_really_broken_whatsapp_is_still_degraded(monkeypatch):
    from myagent.wiring import build_executor

    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123")
    import myagent.tools.messaging as messaging

    def boom():
        raise RuntimeError("real backend fault")

    monkeypatch.setattr(messaging, "CloudApiBackend", boom)
    ex, report = build_executor(engine=object())
    assert any(d.startswith("whatsapp") and "real backend fault" in d for d in report.degraded)


# ── 5. every runtime start announces version + pid ──────────────────────────

def test_packaged_entry_announces_version_and_pid():
    src = (pathlib.Path(__file__).resolve().parents[1] / "runtime" / "packaged_entry.py").read_text(encoding="utf-8")
    assert "AURA runtime v%s starting (pid %d" in src
    assert "__version__" in src
