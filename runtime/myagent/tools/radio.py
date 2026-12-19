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

import subprocess
from dataclasses import dataclass
from typing import Any

from ..errors import ToolFailed

#: Windows.Devices.Radios.RadioKind: Wi-Fi = 1, Bluetooth = 5 (Other=0 …)
RADIO_KINDS: dict[str, int] = {"wifi": 1, "bluetooth": 5}

#: RadioAccessStatus: Allowed = 1 (anything else is a refusal)
_ACCESS_ALLOWED = 1


# ── v7.6: netsh output parsing (pure functions — tested without Windows) ────

def _parse_networks(output: str) -> list[dict]:
    """Parse `netsh wlan show networks mode=bssid` into ssid/signal/security rows."""
    rows: list[dict] = []
    current: dict | None = None
    for line in (output or "").splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("ssid") and " : " in stripped:
            name = stripped.split(" : ", 1)[1].strip()
            if not name:
                current = None          # hidden network — skip, never guess a name
                continue
            current = {"ssid": name, "signal": "", "security": ""}
            rows.append(current)
        elif current is not None and " : " in stripped:
            key, value = stripped.split(" : ", 1)
            key = key.strip().lower()
            if key.startswith("signal"):
                current["signal"] = value.strip()
            elif key.startswith("authentication"):
                current["security"] = value.strip()
    return rows


def _parse_interfaces(output: str) -> str:
    """Parse `netsh wlan show interfaces` → the currently connected SSID (or '')."""
    for line in (output or "").splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("ssid") and " : " in stripped:
            return stripped.split(" : ", 1)[1].strip()
    return ""


def _parse_profiles(output: str) -> list[str]:
    """Parse `netsh wlan show profiles` → saved profile names."""
    names: list[str] = []
    for line in (output or "").splitlines():
        stripped = line.strip()
        for marker in ("All User Profile", "User Profile", "All User Profile     ",
                       "Group Policy Profile"):
            if marker in stripped and " : " in stripped:
                names.append(stripped.split(" : ", 1)[1].strip())
                break
    return names


def _netsh(*args: str) -> str:
    """Fixed-argv netsh — never a shell string, never user text in a command line.

    The ssid reaches netsh only as one argv element of a shell=False list, so no
    injection is possible; the timeout keeps a wedged WLAN service from hanging
    the runtime."""
    try:
        out = subprocess.run(                     # noqa: S603 — fixed argv, no shell
            ["netsh", *args], shell=False, capture_output=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolFailed(f"netsh {' '.join(args[:2])} failed: {exc}") from exc
    text = (out.stdout or b"").decode("utf-8", errors="replace")
    if out.returncode != 0:
        raise ToolFailed(
            f"netsh {' '.join(args[:2])} refused (exit {out.returncode})")
    return text


@dataclass
class RadioControl:
    """The action layer: a backend or a loud refusal."""

    backend: Any = None

    def set_state(self, radio: str, enabled: bool) -> dict:
        if self.backend is None:
            raise ToolFailed("no radio backend installed (needs Windows: winsdk Radio API)")
        return self.backend.set_state(radio, bool(enabled))

    def list_networks(self) -> dict:
        """R0: what networks Windows can see + which one we are on (read-only)."""
        if self.backend is None:
            raise ToolFailed("no radio backend installed (needs Windows: netsh wlan)")
        return self.backend.list_networks()

    def connect(self, ssid: str) -> dict:
        """R2: join a **saved** profile. Passwords are never handled here — a new
        network joins once through Windows' own dialog first."""
        if self.backend is None:
            raise ToolFailed("no radio backend installed (needs Windows: netsh wlan)")
        if not isinstance(ssid, str) or not ssid.strip() or len(ssid) > 32 \
                or any(ord(c) < 32 for c in ssid):
            raise ToolFailed("ssid must be 1..32 printable characters")
        return self.backend.connect(ssid.strip())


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

    # ── v7.6: read the air, join a saved profile ───────────────────────────
    def list_networks(self) -> dict:                # pragma: no cover - Windows only
        networks = _parse_networks(_netsh("wlan", "show", "networks", "mode=bssid"))
        connected = _parse_interfaces(_netsh("wlan", "show", "interfaces"))
        return {"networks": networks, "connected_ssid": connected,
                "count": len(networks), "source": "netsh wlan show networks"}

    def connect(self, ssid: str) -> dict:           # pragma: no cover - Windows only
        profiles = _parse_profiles(_netsh("wlan", "show", "profiles"))
        if not any(p.strip().casefold() == ssid.casefold() for p in profiles):
            raise ToolFailed(
                f"saved profile not found for {ssid!r} — join it once from the "
                "Windows Wi-Fi menu (password stays with Windows), then retry")
        _netsh("wlan", "connect", f"name={ssid}")
        after = _parse_interfaces(_netsh("wlan", "show", "interfaces"))
        connected = after.strip().casefold() == ssid.casefold()
        return {"ssid": ssid, "connected": connected, "connected_ssid": after,
                "source": "netsh wlan connect + show interfaces",
                "note": "" if connected else
                        "Windows did not report a connection to this network yet"}
