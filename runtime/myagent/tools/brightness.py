"""Screen brightness (v9.9): "brightness down" must work like "volume down".

Why this exists (field screenshot, 2026-12-23): the user typed "britness kamao" and
got E_TIMEOUT after four minutes. AURA had NO brightness verb at all — the request
fell through every local intent to the cloud model, which (a) had no tool to plan,
and (b) took 25-60s on this network before failing the old 15s/60s UserCommand
deadline. Brightness needs no intelligence: it is a local, reversible system change
exactly like the volume, and it now runs with no network at all.

Backend contract (mirrors system.py): an object with ``get_brightness() -> int`` and
``set_brightness(level:int) -> int`` — `WmiBrightnessBackend` is the real Windows
one (WmiMonitorBrightness / WmiMonitorBrightnessMethods through PowerShell, no new
Python dependency). Whatever is injected, every value returned is the value the OS
reports back after the change: no simulated brightness, no silent clamp. A display
that does not support software brightness (most external monitors) fails loudly and
honestly, naming the cause.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Any

from ..errors import AuraError, Code, ToolFailed

_PS_GET = ("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness "
           "-ErrorAction Stop).CurrentBrightness")
_PS_SET = ("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods "
           "-ErrorAction Stop).WmiSetBrightness(1, {level})")


@dataclass
class BrightnessControl:
    backend: Any = None          # object with get_brightness() / set_brightness(level)

    def _require(self) -> Any:
        if self.backend is None:
            raise ToolFailed("no brightness backend installed (needs Windows WMI)")
        missing = [m for m in ("get_brightness", "set_brightness")
                   if not callable(getattr(self.backend, m, None))]
        if missing:
            raise ToolFailed("brightness backend cannot " + "/".join(missing))
        return self.backend

    def set_brightness(self, level: int | None = None, delta: int | None = None) -> dict:
        """Absolute level (0..100) OR a relative delta — exactly one of them."""
        if (level is None) == (delta is None):
            raise AuraError("set_brightness takes exactly one of level or delta",
                            code=Code.E_SCHEMA_INVALID)
        backend = self._require()
        before = int(backend.get_brightness())
        if level is not None:
            if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
                raise AuraError(f"brightness level {level!r} outside 0..100",
                                code=Code.E_SCHEMA_INVALID)
            target = level
        else:
            if isinstance(delta, bool) or not isinstance(delta, int) or not -100 <= delta <= 100 or delta == 0:
                raise AuraError(f"brightness delta {delta!r} must be an integer in -100..100, not 0",
                                code=Code.E_SCHEMA_INVALID)
            target = max(0, min(100, before + delta))
        after = int(backend.set_brightness(target))
        return {"level": after, "previous": before,
                "requested_level": level, "requested_delta": delta,
                "changed": after != before}


class WmiBrightnessBackend:
    """Real Windows brightness through WMI (the same store the Settings slider uses).

    Construction is free (same rule as the audio/input backends): the PowerShell
    call happens on first use. `powershell.exe` ships with every Windows install, so
    this needs no new Python dependency. External monitors usually expose no
    WmiMonitorBrightness class — that is reported as an honest ToolFailed in plain
    words, never as a fake success.
    """

    CREATE_NO_WINDOW = 0x08000000

    def _run(self, script: str) -> str:
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=10,
                creationflags=self.CREATE_NO_WINDOW)
        except FileNotFoundError as exc:      # pragma: no cover — Windows always has it
            raise ToolFailed("powershell.exe not found — brightness control unavailable") from exc
        except subprocess.TimeoutExpired as exc:
            raise ToolFailed("brightness query timed out (WMI did not answer in 10s)") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            tail = detail[-1][:160] if detail else "unknown WMI error"
            raise ToolFailed(
                "Brightness control is not supported on this display (no WMI brightness class — "
                f"it may be an external monitor): {tail}")
        return (proc.stdout or "").strip()

    def get_brightness(self) -> int:
        out = self._run(_PS_GET)
        try:
            return max(0, min(100, int(float(out))))
        except ValueError as exc:
            raise ToolFailed(f"could not read the current brightness (got {out!r})") from exc

    def set_brightness(self, level: int) -> int:
        if not isinstance(level, int) or not 0 <= level <= 100:
            raise AuraError(f"brightness level {level!r} outside 0..100", code=Code.E_SCHEMA_INVALID)
        self._run(_PS_SET.format(level=level))
        # the evidence is the OS's own answer AFTER the write — never the request
        return self.get_brightness()
