"""System controls that are cheap and reversible: set_volume, get_volume, set_mute.

The verbs live in the contract (R0 read, R1 change); this module is the code that
actually calls the OS. Level is clamped by the schema (0..100) and checked again here.

Backend contract (v7.1): either the legacy callable ``level -> level`` (tests inject
that) or an object with ``set_level`` / ``get_level`` / ``set_mute`` / ``get_mute`` —
`PycawBackend` is the real one (Windows Core Audio through pycaw). Whatever is injected,
every value returned is the value the OS reports back: no simulated volume, no silent
mute. With no backend each verb raises `E_TOOL_FAILED` naming what is missing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import AuraError, Code, ToolFailed


@dataclass
class SystemControl:
    backend: Any = None          # callable(level:int) -> level, or an AudioBackend-shaped object

    def _require(self, *methods: str) -> Any:
        if self.backend is None:
            raise ToolFailed("no audio backend installed (needs Windows Core Audio / pycaw)")
        missing = [m for m in methods if not callable(getattr(self.backend, m, None))]
        if missing:
            raise ToolFailed("audio backend cannot "
                             + "/".join(missing) + " (needs the pycaw-shaped backend)")
        return self.backend

    def set_volume(self, level: int) -> dict:
        if not isinstance(level, int) or not 0 <= level <= 100:
            raise AuraError(f"volume level {level!r} outside 0..100", code=Code.E_SCHEMA_INVALID)
        if self.backend is None:
            raise ToolFailed("no audio backend installed (needs Windows Core Audio / pycaw)")
        if callable(getattr(self.backend, "set_level", None)):
            after = int(self.backend.set_level(level))
        elif callable(self.backend):
            after = int(self.backend(level))          # legacy injected callable
        else:
            raise ToolFailed("audio backend cannot set_level (needs the pycaw-shaped backend)")
        return {"level": after, "requested": level, "changed": after != level}

    def adjust_volume(self, delta: int) -> dict:
        """Relative change ("turn the volume down"): read the level the OS reports, add delta,
        clamp to 0..100, write back. The evidence always carries before and after."""
        if not isinstance(delta, int) or not -100 <= delta <= 100 or delta == 0:
            raise AuraError(f"volume delta {delta!r} must be an integer in -100..100, not 0",
                            code=Code.E_SCHEMA_INVALID)
        backend = self._require("get_level", "set_level")
        before = int(backend.get_level())
        target = max(0, min(100, before + delta))
        after = int(backend.set_level(target))
        return {"level": after, "previous": before, "requested_delta": delta,
                "applied_delta": after - before}

    def get_volume(self) -> dict:
        backend = self._require("get_level", "get_mute")
        return {"level": int(backend.get_level()), "muted": bool(backend.get_mute())}

    def set_mute(self, muted: bool) -> dict:
        backend = self._require("set_mute", "get_mute")
        after = bool(backend.set_mute(bool(muted)))
        return {"muted": after, "requested": bool(muted), "changed": after != bool(muted)}


class PycawBackend:
    """Real Windows Core Audio via pycaw.

    Construction is free (same rule as the input backends): the imports and the COM
    activation happen on first use, inside `_endpoint()`. A machine without pycaw or
    without an audio device fails at the verb — loudly, naming the cause — and never
    at wiring time where the report would just say "degraded" and the verb would
    still be untested.
    """

    _volume: Any = None

    def _endpoint(self) -> Any:
        if self._volume is not None:
            return self._volume
        try:
            from comtypes import CLSCTX_ALL          # noqa: PLC0415 — Windows-only, on demand
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume  # noqa: PLC0415
        except ImportError as exc:
            raise ToolFailed(f"pycaw/comtypes not installed: {exc}") from exc
        speakers = AudioUtilities.GetSpeakers()
        if speakers is None:
            raise ToolFailed("no default audio output device")
        # v13.4 field fix (runtime.log 2026-12-24): pycaw changed its API. Older
        # pycaw returned the raw IMMDevice, which must be Activated; the pycaw
        # we ship (requirements.lock) returns its own AudioDevice wrapper, which
        # has NO .Activate and exposes .EndpointVolume directly. The old call
        # crashed every volume verb with
        #   AttributeError: 'AudioDevice' object has no attribute 'Activate'
        # which the user heard as "যান্ত্রিক ত্রুটি" and which killed the device
        # self-test's volume check. Support both APIs; name the shape if neither.
        endpoint = getattr(speakers, "EndpointVolume", None)
        if endpoint is not None:
            self._volume = endpoint
            return self._volume
        activate = getattr(speakers, "Activate", None)
        if activate is not None:
            interface = activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._volume = interface.QueryInterface(IAudioEndpointVolume)
            return self._volume
        raise ToolFailed(
            f"the installed pycaw ({getattr(__import__('pycaw'), '__version__', 'unknown')}) "
            f"exposes neither EndpointVolume nor Activate on "
            f"{type(speakers).__name__} — volume control cannot start honestly")

    def set_level(self, level: int) -> int:
        self._endpoint().SetMasterVolumeLevelScalar(
            max(0.0, min(1.0, level / 100.0)), None)
        return self.get_level()

    def get_level(self) -> int:
        return int(round(self._endpoint().GetMasterVolumeLevelScalar() * 100))

    def set_mute(self, muted: bool) -> bool:
        self._endpoint().SetMute(1 if muted else 0, None)
        return self.get_mute()

    def get_mute(self) -> bool:
        return bool(self._endpoint().GetMute())
