"""System controls that are cheap and reversible. One verb in the contract: set_volume.

Deliberately tiny: no shutdown, no sleep, no "run anything". Level is clamped by the schema
(0..100) and checked again here, because the schema is a contract and this is the code that
actually calls the OS.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..errors import AuraError, Code, ToolFailed


@dataclass
class SystemControl:
    backend: Any = None          # callable(level:int) -> int (the level the OS reports back)

    def set_volume(self, level: int) -> dict:
        if not isinstance(level, int) or not 0 <= level <= 100:
            raise AuraError(f"volume level {level!r} outside 0..100", code=Code.E_SCHEMA_INVALID)
        if self.backend is None:
            raise ToolFailed("no audio backend installed (needs Windows Core Audio / pycaw)")
        after = int(self.backend(level))
        return {"level": after, "requested": level, "changed": after != level}
