"""P1 — the composition root: wire what exists, degrade honestly, never fake.

These run on every platform: the non-Windows path asserts fail-closed defaults,
and the wired path runs by patching `os.name` (constructing the backend objects
touches no OS API — their imports are lazy, which is exactly why this works).
The real-Windows assertions live in `test_wiring_windows.py` on the CI runner.
"""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.perception.capture import WindowsCaptureBackend  # noqa: E402
from myagent.perception.ocr import ContextExtractor, WindowsOcrBackend  # noqa: E402
from myagent.tools.browser import HttpFetchBackend  # noqa: E402
from myagent.tools.windows_input import WindowsInputBackend  # noqa: E402
from myagent.tools.windows_uia import Uia, WindowsUiaBackend  # noqa: E402
from myagent.wiring import WiringReport, build_executor, build_extractor, build_runtime  # noqa: E402


@pytest.mark.skipif(os.name == "nt", reason="asserts the non-Windows path")
def test_off_windows_every_backend_degrades_to_fail_closed_defaults():
    ex, report = build_executor(engine=object())
    assert ex.uia.backend is None, "no UIA backend may be claimed off Windows"
    assert ex.broker.backend is None
    assert ex.browser.backend is None
    assert ex.inputs.backend is None, "no input backend may be claimed off Windows"
    assert report.uia is False and report.capture is False and report.browser is False
    assert report.inputs is False
    assert any("not Windows" in d for d in report.degraded), report.degraded
    extractor = build_extractor(report)
    assert extractor.ocr is None and report.ocr is False


def test_on_windows_the_real_backends_are_wired(monkeypatch):
    monkeypatch.setattr("myagent.wiring._is_windows", lambda: True)
    # a configured WhatsApp Cloud API is an env question, not a platform one
    monkeypatch.setenv("WHATSAPP_TOKEN", "test-token")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "12345")
    ex, report = build_executor(engine=object())
    assert isinstance(ex.uia, Uia)
    assert isinstance(ex.uia.backend, WindowsUiaBackend)
    assert callable(ex.uia.foreground), "the real foreground check must be wired"
    assert ex.uia.foreground("any-title") in (True, False), "check must answer, not raise"
    # v13.20: Broker backend is the WGC-first selector; mss remains its fallback
    from myagent.perception.wgc_capture import WgcWindowCapture, WindowCapture
    assert isinstance(ex.broker.backend, WindowCapture)
    assert isinstance(ex.broker.backend.wgc, WgcWindowCapture)
    assert isinstance(ex.broker.backend.fallback, WindowsCaptureBackend)
    # CDP Phase A: CDP-first backend over the HTTP fetch fallback
    from myagent.tools.browser_cdp import CdpBackend
    assert isinstance(ex.browser.backend, CdpBackend)
    assert isinstance(ex.browser.backend.fallback, HttpFetchBackend)
    assert isinstance(ex.inputs.backend, WindowsInputBackend)
    assert report.uia and report.foreground and report.capture and report.browser
    assert report.inputs is True
    # v7.1 gap backends: launcher, audio, status, radios, whatsapp
    from myagent.tools.apps import AppLauncher, WindowsLauncher
    from myagent.tools.radio import RadioControl, WindowsRadioBackend
    from myagent.tools.status import StatusProbe, WindowsStatusBackend
    from myagent.tools.system import PycawBackend, SystemControl
    assert isinstance(ex.launcher, AppLauncher) and isinstance(ex.launcher.backend, WindowsLauncher)
    assert isinstance(ex.system, SystemControl) and isinstance(ex.system.backend, PycawBackend)
    assert isinstance(ex.status, StatusProbe) and isinstance(ex.status.backend, WindowsStatusBackend)
    assert isinstance(ex.radio, RadioControl) and isinstance(ex.radio.backend, WindowsRadioBackend)
    assert report.launcher and report.audio and report.status and report.radio
    assert report.whatsapp is True
    assert report.degraded == [], report.degraded


def test_extractor_wires_the_real_ocr_only_on_windows(monkeypatch):
    monkeypatch.setattr("myagent.wiring._is_windows", lambda: True)
    report = WiringReport()
    extractor = build_extractor(report)
    assert isinstance(extractor.ocr, WindowsOcrBackend) and report.ocr is True

    monkeypatch.setattr("myagent.wiring._is_windows", lambda: False)
    report2 = WiringReport()
    extractor2 = build_extractor(report2)
    assert extractor2.ocr is None and report2.ocr is False
    assert any("not Windows" in d for d in report2.degraded)


def test_build_runtime_shares_one_engine_and_injects_everything(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path / "aura-home"))
    monkeypatch.setattr("myagent.wiring._is_windows", lambda: True)
    runtime, report = build_runtime()
    assert runtime.executor is not None
    # one engine: an approval minted by the executor is verified by the runtime
    assert runtime.executor.engine is runtime.engine
    assert isinstance(runtime.executor.uia.backend, WindowsUiaBackend)
    assert isinstance(runtime.extractor.ocr, WindowsOcrBackend)
    assert isinstance(runtime.executor.inputs.backend, WindowsInputBackend)
    assert report.uia and report.ocr and report.capture and report.browser and report.inputs
    assert "wired=" in report.summary()


def test_report_summary_names_what_is_missing():
    report = WiringReport(degraded=["uia: no pywinauto"])
    text = report.summary()
    assert "wired=none" in text and "uia: no pywinauto" in text
