"""P1 — the composition root: which real backends the packaged app runs with.

Gap analysis G1: the classes existed but `packaged_entry` built a Runtime with
plain defaults, so an installed app could not be assumed to click, capture, read
or browse. This module is the single place where that decision is made.

The honesty rules:

* **Real where possible.** On Windows the real UIA/capture/OCR/browser backends
  and the real foreground check are wired in.
* **Degrade, never fake.** A backend that cannot be constructed (or a
  non-Windows host) keeps the default `None`, which fails closed at use time
  with `E_TOOL_FAILED` — and the reason lands in `WiringReport.degraded`.
* **One engine.** The executor and the runtime share the same `PolicyEngine`
  instance, so an approval minted by one is verified by the other.
"""
from __future__ import annotations

import logging
import os
import pathlib
from dataclasses import dataclass, field

from .perception.capture import Broker, WindowsCaptureBackend
from .perception.events import windows_foreground
from .perception.ocr import ContextExtractor, WindowsOcrBackend
from .tools.browser import Browser, PlaywrightBackend
from .tools.executor import Executor
from .tools.windows_input import WindowsInput, WindowsInputBackend
from .tools.windows_uia import Uia, WindowsUiaBackend

log = logging.getLogger("aura.wiring")


def _is_windows() -> bool:
    """Patchable platform probe: tests flip this instead of `os.name`, which
    would also flip `pathlib.Path` into WindowsPath and explode off Windows."""
    return os.name == "nt"


def _foreground_holds(window_title: str) -> bool:
    """Real foreground check: the target must be the OS's foreground window."""
    return windows_foreground() == window_title


@dataclass
class WiringReport:
    """Exactly what was wired — asserted by tests, logged at startup."""

    uia: bool = False
    foreground: bool = False
    capture: bool = False
    ocr: bool = False
    browser: bool = False
    inputs: bool = False
    degraded: list[str] = field(default_factory=list)

    def summary(self) -> str:
        on = [n for n in ("uia", "foreground", "capture", "ocr", "browser", "inputs")
              if getattr(self, n)]
        return f"wired={','.join(on) or 'none'}; degraded={'; '.join(self.degraded) or 'none'}"


def build_executor(engine) -> tuple[Executor, WiringReport]:
    report = WiringReport()
    ex = Executor(engine=engine)
    if not _is_windows():
        report.degraded = ["uia", "foreground", "capture", "browser (not Windows)",
                           "input (not Windows)"]
        return ex, report
    try:
        ex.uia = Uia(backend=WindowsUiaBackend(), foreground=_foreground_holds)
        report.uia = report.foreground = True
    except Exception as exc:  # noqa: BLE001 — any construction failure degrades
        report.degraded.append(f"uia: {exc}")
    try:
        ex.broker = Broker(backend=WindowsCaptureBackend())
        report.capture = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"capture: {exc}")
    try:
        # Constructing is free (playwright imports on first use); in a build
        # without it the verb fails closed with a worker-side import error.
        ex.browser = Browser(backend=PlaywrightBackend())
        report.browser = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"browser: {exc}")
    try:
        # window + keyboard/mouse verbs (Phase 3): pygetwindow/pywinauto are in
        # the lock; construction imports nothing, the verbs import on first use.
        ex.inputs = WindowsInput(backend=WindowsInputBackend())
        report.inputs = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"input: {exc}")
    return ex, report


def build_extractor(report: WiringReport) -> ContextExtractor:
    if not _is_windows():
        report.degraded.append("ocr (not Windows)")
        return ContextExtractor()
    try:
        report.ocr = True
        return ContextExtractor(ocr=WindowsOcrBackend())
    except Exception as exc:  # noqa: BLE001
        report.ocr = False
        report.degraded.append(f"ocr: {exc}")
        return ContextExtractor()


def build_runtime() -> tuple["Runtime", WiringReport]:
    """The packaged entry's factory: one engine, real backends where they
    exist, fail-closed defaults where they don't, and a report of which."""
    from .policy.policy import PolicyEngine
    from .providers.router import GeminiProvider, GrokProvider, Router
    from .runtime import Runtime
    from .storage.db import Store

    engine = PolicyEngine()
    executor, report = build_executor(engine)
    extractor = build_extractor(report)
    data_dir = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(
        router=Router([GeminiProvider(), GrokProvider()]),
        store=Store(data_dir / "aura.db"),
        engine=engine,
        executor=executor,
        extractor=extractor,
    )
    log.info("wiring: %s", report.summary())
    return runtime, report
