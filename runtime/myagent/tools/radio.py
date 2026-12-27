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


# ── v7.6/7.9: netsh output parsing (pure functions — tested without Windows) ──
# v7.9: locale-tolerant. netsh translates its KEYS per Windows display language
# (Signal -> its Bengali-script label, …) but keeps the " : " shape and the numeric block index,
# so parsing is structural first, key-alias second. The doctor can dump a raw
# sample so any missing language variant gets added from real output, not guesses.

import re as _re

_SSID_RE = _re.compile(r"(^|[^a-z])ssid([^a-z]|$)")
_SSID_KEYS = ("এসএসআইডি", "এস এস আই ডি", "নেটওয়ার্কের নাম")


def _is_ssid_key(low: str) -> bool:
    return bool(_SSID_RE.search(low)) or any(alias in low for alias in _SSID_KEYS)
_STATE_KEYS = ("state", "স্টেট", "অবস্থা")
_AUTH_KEYS = ("authentication", "auth", "প্রমাণীকরণ", "প্রমাণ")
_CONNECTED_WORDS = ("connected", "সংযুক্ত", "যুক্ত")
_PROFILE_KEYS = ("profile", "প্রোফাইল")


def _kv(line: str) -> tuple[str, str] | None:
    if ":" not in line:
        return None
    key, _, value = line.strip().partition(":")
    key, value = key.strip(), value.strip()
    if not key or not value:
        return None
    return key, value


def _parse_networks(output: str) -> list[dict]:
    """`netsh wlan show networks` → ssid/signal/security rows, any display language.

    A block starts at an SSID-shaped key ("SSID 1 :" in English, an alias in
    others). Signal is the property whose value ends in %; security is the
    authentication-shaped property. Hidden networks are skipped — never guessed.
    """
    rows: list[dict] = []
    current: dict | None = None
    for raw in (output or "").splitlines():
        pair = _kv(raw)
        if pair is None:
            continue
        key, value = pair
        low = key.casefold()
        if _is_ssid_key(low):
            if not value:
                current = None
                continue
            current = {"ssid": value, "signal": "", "security": ""}
            rows.append(current)
            continue
        if current is None:
            continue
        if value.endswith("%") and not current["signal"]:
            current["signal"] = value
        elif (any(a in low for a in _AUTH_KEYS) or "WPA" in value.upper()
              or "WEP" in value.upper()) and not current["security"]:
            current["security"] = value
    return rows


def _parse_interfaces(output: str) -> str:
    """`netsh wlan show interfaces` → the currently connected SSID (or '')."""
    ssid = ""
    for raw in (output or "").splitlines():
        pair = _kv(raw)
        if pair is None:
            continue
        key, value = pair
        low = key.casefold()
        if _is_ssid_key(low) and not ssid:
            ssid = value
        elif any(alias in low for alias in _STATE_KEYS):
            if value.casefold().rstrip(".") not in _CONNECTED_WORDS:
                return ""          # an explicit "disconnected" wins over a stale ssid
    return ssid


def _parse_profiles(output: str) -> list[str]:
    """`netsh wlan show profiles` → saved profile names, any display language."""
    names: list[str] = []
    for raw in (output or "").splitlines():
        pair = _kv(raw)
        if pair is None:
            continue
        key, value = pair
        low = key.casefold()
        if any(alias in low for alias in _PROFILE_KEYS):
            if value and value not in ("<None>", "(none)"):
                names.append(value)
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
