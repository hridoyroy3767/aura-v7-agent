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
from .tools.apps import AppLauncher, WindowsLauncher
from .tools.browser import Browser, PlaywrightBackend
from .tools.executor import Executor
from .tools.radio import RadioControl, WindowsRadioBackend
from .tools.status import StatusProbe, WindowsStatusBackend
from .tools.system import PycawBackend, SystemControl
from .tools.brightness import BrightnessControl, WmiBrightnessBackend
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
    # v7.1 — the four Phase 0 gap backends: launcher (open_app/ms-settings), audio
    # (volume/mute), status (battery/disk/ram/cpu/net), radios (Wi-Fi/Bluetooth)
    launcher: bool = False
    audio: bool = False
    status: bool = False
    radio: bool = False
    whatsapp: bool = False
    brightness: bool = False   # v9.9 — screen brightness (WMI)
    vision_control: bool = False  # v13.0 — see the screen, then click/type
    degraded: list[str] = field(default_factory=list)
    optional: list[str] = field(default_factory=list)  # v13.10: not set up ≠ broken

    def summary(self) -> str:
        on = [n for n in ("uia", "foreground", "capture", "ocr", "browser", "inputs",
                          "launcher", "audio", "status", "radio", "whatsapp", "brightness",
                          "vision_control")
              if getattr(self, n)]
        base = f"wired={','.join(on) or 'none'}; degraded={'; '.join(self.degraded) or 'none'}"
        if self.optional:
            base += f"; optional (not configured): {'; '.join(self.optional)}"
        return base


def build_executor(engine) -> tuple[Executor, WiringReport]:
    report = WiringReport()
    ex = Executor(engine=engine)
    # WhatsApp Cloud API is cross-platform HTTP: wire it before the Windows gate so a
    # configured machine sends for real even off-Windows (tests inject their own).
    try:
        from .tools.messaging import CloudApiBackend
        ex.outbox.backend = CloudApiBackend()   # raises when the env creds are absent
        report.whatsapp = True
    except Exception as exc:  # noqa: BLE001 — optional backend, named honestly
        # v13.10: an OPTIONAL backend the user never configured is not "degraded"
        # (broken) — it is simply not set up. Real setup failures still land in
        # degraded with their reason.
        if type(exc).__name__ == "NotConfigured":
            report.optional.append("whatsapp (send/receive WhatsApp messages — needs "
                                   "WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID)")
        else:
            report.degraded.append(f"whatsapp: {exc}")
    # v7.3 — live weather is keyless and platform-agnostic: available everywhere.
    try:
        from .tools.weather import WeatherProbe
        ex.weather = WeatherProbe()
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"weather: {exc}")
    # v7.4 — screenshot explanation rides the same providers as the planner
    # (describe_image is a separate, R2-gated call), and the managed Aura browser
    # whose tab text we can read is cross-platform config that degrades at use.
    try:
        from .providers.router import Router, build_providers
        ex.router = Router(build_providers())
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"vision: {exc}")
    try:
        from .tools.tabview import PlaywrightTabBackend, TabView
        ex.tabview = TabView(backend=PlaywrightTabBackend())
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"tabview: {exc}")
    if not _is_windows():
        report.degraded.extend(["uia", "foreground", "capture", "browser (not Windows)",
                                "input (not Windows)",
                                "launcher/audio/status/radio (not Windows)"])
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
        # v7.3 — screenshot/recording for the user's own screen, saved only to AURA_HOME.
        from .tools.screen import MssBackend, ScreenCapture
        ex.screen = ScreenCapture(backend=MssBackend())
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"screen: {exc}")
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
    try:
        # v13.0 — vision-based screen control. Capture + pointer need Windows;
        # the looking itself rides the same router as explain_screenshot, and a
        # missing provider still fails honestly at use time (ConfigMissing).
        from .tools.vision_control import UiaTextFinder, VisionControl, WindowsPointerBackend

        def _vision_call(png: bytes, prompt: str) -> str:
            if ex.router is None:
                raise RuntimeError("no AI provider is configured")
            return ex.router.describe_image(png, prompt)

        # v13.1 — the text fast path: when the target's own label is visible in
        # the foreground window's UIA tree, locate uses its real rectangle —
        # exact pixels, no AI call, nothing leaves the machine. Missing UIA or a
        # miss just skips the rung; the vision ladder still runs.
        uia_finder = None
        if ex.uia is not None and ex.uia.backend is not None:
            uia_finder = UiaTextFinder(backend=ex.uia.backend,
                                       foreground_title=windows_foreground)

        ex.vision_control = VisionControl(frames=ex.screen, vision=_vision_call,
                                          pointer=WindowsPointerBackend(),
                                          uia_find=(uia_finder.find if uia_finder else None))
        report.vision_control = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"vision control: {exc}")
    try:
        # v13.12 — the Computer Use Engine (capture → analyze → find → click →
        # verify): local OCR + UIA understanding; the UIA rectangle is the first
        # click rung and VisionControl's locate ladder the second; the same
        # Windows pointer/foreground backends. Any failure → cue stays None and
        # the verb fails honestly at use time (never a fabricated screen result).
        from .tools.computer_use import ComputerUse

        _cue_ocr = None
        try:
            from .perception.ocr import WindowsOcrBackend
            _cue_ocr = WindowsOcrBackend()
        except Exception:  # noqa: BLE001 — analyze degrades to UIA-only
            _cue_ocr = None
        from .tools.window_manager import WindowManager
        ex.cue = ComputerUse(
            frames=ex.screen,
            ocr=_cue_ocr,
            uia=ex.uia.backend if ex.uia is not None else None,
            pointer=WindowsPointerBackend(),
            foreground=windows_foreground,
            vision_fallback=(ex.vision_control.click_target
                             if ex.vision_control is not None else None),
            # P0 §26: never let find/click/analyze target AURA's own window
            own_rect=(lambda: WindowManager().own_window_rect()),
        )
    except Exception as exc:  # noqa: BLE001 — honest gap at use time
        ex.cue = None
        report.degraded.append(f"computer use engine: {exc}")
    # ── v7.1 gap backends: launcher / audio / status / radios (ADR-011 pattern) ──
    try:
        ex.launcher = AppLauncher(backend=WindowsLauncher())
        report.launcher = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"launcher: {exc}")
    try:
        ex.system = SystemControl(backend=PycawBackend())
        report.audio = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"audio: {exc}")
    try:
        # v9.9 — screen brightness (WMI). Construction is free; a display without
        # software brightness fails at the verb with an honest message.
        ex.brightness = BrightnessControl(backend=WmiBrightnessBackend())
        report.brightness = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"brightness: {exc}")
    try:
        ex.status = StatusProbe(backend=WindowsStatusBackend())
        report.status = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"status: {exc}")
    try:
        ex.radio = RadioControl(backend=WindowsRadioBackend())
        report.radio = True
    except Exception as exc:  # noqa: BLE001
        report.degraded.append(f"radio: {exc}")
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
    from .providers.router import Router, build_providers
    from .runtime import Runtime
    from .storage.db import Store

    engine = PolicyEngine()
    executor, report = build_executor(engine)
    extractor = build_extractor(report)
    data_dir = pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(
        router=Router(build_providers()),
        store=Store(data_dir / "aura.db"),
        engine=engine,
        executor=executor,
        extractor=extractor,
    )
    log.info("wiring: %s", report.summary())
    return runtime, report
