"""Radio on/off (v7.1): Wi-Fi and Bluetooth through the Windows Radio Manager API.

The verbs are R2 in the contract — a network kill switch needs spoken confirmation, and
this module never runs without the approval gate in front of it. The OS call is
`Windows.Devices.Radios` through `winsdk` (already in the frozen runtime): set state,
then **read back what Windows now reports** — the evidence's `state_after` is the
radio's own answer, not the request echoed back.

Windows is allowed to refuse (hardware, policy, the consent banner): refusal raises
`E_TOOL_FAILED` with the access status, and a machine with no such radio says so
instead of pretending the switch worked. The coroutine runs on a dedicated thread
with its own event loop so the verb works from sync code and from the async session
loop alike.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import ToolFailed

#: Windows.Devices.Radios.RadioKind: Wi-Fi = 1, Bluetooth = 5 (Other=0 …)
RADIO_KINDS: dict[str, int] = {"wifi": 1, "bluetooth": 5}

#: RadioAccessStatus: Allowed = 1 (anything else is a refusal)
_ACCESS_ALLOWED = 1


@dataclass
class RadioControl:
    """The action layer: a backend or a loud refusal."""

    backend: Any = None

    def set_state(self, radio: str, enabled: bool) -> dict:
        if self.backend is None:
            raise ToolFailed("no radio backend installed (needs Windows: winsdk Radio API)")
        return self.backend.set_state(radio, bool(enabled))


class WindowsRadioBackend:
    """Real Radio Manager calls. Windows only; imports happen inside the coroutine."""

    def set_state(self, radio: str, enabled: bool) -> dict:
        if radio not in RADIO_KINDS:
            raise ToolFailed(f"unknown radio {radio!r}")
        import asyncio

        async def work() -> dict:
            from winsdk.windows.devices.radios import Radio, RadioState
            kind = RADIO_KINDS[radio]
            radios = await Radio.get_radios_async()
            target = next((r for r in radios if int(r.kind) == kind), None)
            if target is None:
                raise ToolFailed(f"no {radio} radio visible to Windows on this machine")
            want = RadioState.ON if enabled else RadioState.OFF
            was = "on" if target.state == RadioState.ON else "off"
            if target.state != want:
                status = await target.set_state_async(want)
                if int(status) != _ACCESS_ALLOWED:
                    raise ToolFailed(
                        f"Windows refused to change the {radio} radio "
                        f"(RadioAccessStatus={int(status)})")
            # read back from the radio itself — the OS is the source of truth
            after = await Radio.get_radios_async()
            mine = next((r for r in after if int(r.kind) == kind), target)
            now = "on" if mine.state == RadioState.ON else "off"
            return {"radio": radio, "requested": bool(enabled), "state_before": was,
                    "state_after": now, "changed": now != was}

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, work()).result(timeout=15)
