"""P1 — on the real Windows runner, the packaged composition root must wire the
real classes. This is the acceptance for gap-analysis G1: an installed app gets
UIA + foreground + capture + OCR + browser, or the report says exactly what is
missing (never a silent default)."""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="real wiring only exists on Windows")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.perception.capture import WindowsCaptureBackend  # noqa: E402
from myagent.perception.wgc_capture import WindowCapture  # noqa: E402
from myagent.perception.ocr import WindowsOcrBackend  # noqa: E402
from myagent.tools.browser import HttpFetchBackend  # noqa: E402
from myagent.tools.windows_input import WindowsInputBackend  # noqa: E402
from myagent.tools.windows_uia import WindowsUiaBackend  # noqa: E402
from myagent.wiring import build_runtime  # noqa: E402


def test_packaged_runtime_wires_the_real_backends_on_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_HOME", str(tmp_path / "aura-home"))
    # WhatsApp Cloud API is an env question: give the wiring test credentials so the
    # report can assert *nothing* degrades on a fully configured runner.
    monkeypatch.setenv("WHATSAPP_TOKEN", "ci-wiring-token")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "12345")
    runtime, report = build_runtime()
    assert report.degraded == [], f"nothing may degrade on the runner: {report.summary()}"
    assert report.uia and report.foreground and report.capture and report.ocr and report.browser, report.summary()
    assert report.inputs, f"window/input must be wired on Windows: {report.summary()}"
    # v7.1 gap backends must be present on a real Windows runner too
    assert report.launcher and report.audio and report.status and report.radio, report.summary()
    assert report.whatsapp, "configured WhatsApp Cloud API must be wired"
    from myagent.tools.apps import AppLauncher, WindowsLauncher
    from myagent.tools.radio import RadioControl, WindowsRadioBackend
    from myagent.tools.status import StatusProbe, WindowsStatusBackend
    from myagent.tools.system import PycawBackend, SystemControl
    ex = runtime.executor
    assert isinstance(ex.launcher, AppLauncher) and isinstance(ex.launcher.backend, WindowsLauncher), report.summary()
    assert isinstance(ex.system, SystemControl) and isinstance(ex.system.backend, PycawBackend), report.summary()
    assert isinstance(ex.status, StatusProbe) and isinstance(ex.status.backend, WindowsStatusBackend), report.summary()
    assert isinstance(ex.radio, RadioControl) and isinstance(ex.radio.backend, WindowsRadioBackend), report.summary()
    assert isinstance(runtime.executor.uia.backend, WindowsUiaBackend), report.summary()
    # v13.20 wiring: the broker's backend is the WGC-first WindowCapture
    # (mss fallback inside), not the older capture.WindowsCaptureBackend.
    assert isinstance(runtime.executor.broker.backend, (WindowCapture, WindowsCaptureBackend)), report.summary()
    # CDP Phase A: CDP-first backend over the HTTP fetch fallback
    from myagent.tools.browser_cdp import CdpBackend
    assert isinstance(runtime.executor.browser.backend, CdpBackend), report.summary()
    assert isinstance(runtime.executor.browser.backend.fallback, HttpFetchBackend)
    assert isinstance(runtime.executor.inputs.backend, WindowsInputBackend), report.summary()
    assert isinstance(runtime.extractor.ocr, WindowsOcrBackend), report.summary()
    assert runtime.executor.engine is runtime.engine, report.summary()
