"""Windows-half verification: the seams that only a real Windows box can prove.

Two tiers, both honest about what is *not* built:
* always-run — the injected providers' fail-closed behaviour (pywinauto and the
  OCR backend are not installed anywhere, so the loud refusal is the evidence);
* Windows-only (skipif os.name != "nt") — the real user32 foreground provider
  and the import-guarded pywinauto path exercised on the actual Windows CI
  runner. Nothing here pretends an optional dependency exists: if pywinauto is
  ever installed, the test tolerates the backend answering instead of refusing.
"""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest
from myagent.errors import ToolFailed
from myagent.perception.capture import Frame
from myagent.perception.events import Observer, windows_foreground
from myagent.perception.ocr import ContextExtractor
from myagent.tools.windows_uia import Uia


# ── always-run: guards behave the same on every OS ──────────────────────────
def test_foreground_provider_is_none_off_windows():
    if os.name == "nt":
        pytest.skip("the Windows runner proves this in the tests below")
    assert windows_foreground() is None


def test_uia_without_a_backend_refuses_loudly():
    with pytest.raises(ToolFailed) as exc:
        Uia().click("Notepad", "OK")
    assert "no UIA backend installed" in str(exc.value)


def test_ocr_without_a_backend_and_without_a_tree_refuses_loudly():
    frame = Frame(png=b"png-bytes", dpi=96, window_title="Notepad")
    with pytest.raises(ToolFailed) as exc:
        ContextExtractor().extract(frame)
    assert "no OCR backend installed" in str(exc.value)


# ── Windows-only: the real OS calls ─────────────────────────────────────────
@pytest.mark.skipif(os.name != "nt", reason="real user32 calls only exist on Windows")
def test_real_windows_foreground_is_none_or_a_title():
    title = windows_foreground()
    assert title is None or isinstance(title, str)
    assert title is None or 0 < len(title) <= 1024


@pytest.mark.skipif(os.name != "nt", reason="observes the real Windows desktop")
def test_real_observer_polls_the_live_desktop_without_crashing():
    observer = Observer(opt_in=True, min_interval_s=0, foreground=windows_foreground)
    events = observer.poll()
    assert all(event.kind == "focus_changed" for event in events)
    assert all(len(event.window) <= 200 for event in events)


@pytest.mark.skipif(os.name != "nt", reason="pywinauto import guard on real Windows")
def test_real_uia_backend_guard_on_windows():
    from myagent.tools.windows_uia import WindowsUiaBackend

    backend = WindowsUiaBackend()
    with pytest.raises(ToolFailed) as exc:
        backend.find("NoSuchWindow", "OK", None)
    message = str(exc.value)
    # No pywinauto in CI → the import guard refuses. If someone installs it,
    # "no window matches" is the same loud refusal one layer deeper.
    assert "UIA backend unavailable" in message or "no window matches" in message
