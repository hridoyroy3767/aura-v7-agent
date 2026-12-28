"""Read-only system status + the `ms-settings:` door (v7.1).

`get_system_status` reports what Windows reports: battery (None when the machine has
no battery — 255 means "unknown", not 100), disk space, RAM, a sampled CPU busy
percentage, and network connectivity through the Network List Manager. Every number
comes from an OS call behind an injected backend (ADR-011); with no backend the verb
fails loudly rather than inventing a healthy dashboard.

`open_windows_settings(section)` maps a contract enum to the documented `ms-settings:`
URI and hands it to the launcher's `start_uri`. Evidence records the URI Windows was
asked to open — the destination window is not claimed as observed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import ToolFailed

# Documented Windows 10/11 URI aliases — one map, no string building at the call site.
SETTINGS_URIS: dict[str, str] = {
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "personalization": "ms-settings:personalization",
    "windows_update": "ms-settings:windowsupdate",
    "network": "ms-settings:network-status",
    "apps": "ms-settings:appsfeatures",
    "privacy": "ms-settings:privacy",
}


@dataclass
class StatusProbe:
    """The action layer: a backend or a loud refusal."""

    backend: Any = None

    def snapshot(self) -> dict:
        if self.backend is None:
            raise ToolFailed("no system status backend installed (needs Windows: "
                             "kernel32 + Network List Manager)")
        data = dict(self.backend.snapshot())
        required = ("battery_percent", "on_ac", "disk_free_bytes", "disk_total_bytes",
                    "ram_percent", "cpu_percent", "network_connected", "checked_at")
        missing = [k for k in required if k not in data]
        if missing:
            raise ToolFailed(f"status backend returned no {', '.join(missing)}")
        # v13.25.10: own-process facts for honest runtime diagnostics. These
        # are process-local (not OS reads), so they stay OUT of the required
        # backend keys — an unavailable read stays None, never invented.
        try:
            import platform
            data["python_version"] = platform.python_version()
        except Exception:  # noqa: BLE001 — diagnostics must never break status
            data["python_version"] = None
        try:
            import psutil
            data["process_rss_mb"] = round(
                psutil.Process().memory_info().rss / 1_000_000, 1)
        except Exception:  # noqa: BLE001
            data["process_rss_mb"] = None
        # v13.26.19: cumulative adapter counters for the System Status
        # network card — totals since boot, never a fake live throughput.
        try:
            import psutil
            io = psutil.net_io_counters()
            data["net_sent_bytes"] = int(io.bytes_sent) if io else None
            data["net_recv_bytes"] = int(io.bytes_recv) if io else None
        except Exception:  # noqa: BLE001
            data["net_sent_bytes"] = None
            data["net_recv_bytes"] = None
        return data


class WindowsStatusBackend:
    """Real OS reads. Windows only; imports happen inside snapshot()."""

    def snapshot(self) -> dict:
        import ctypes
        import os
        import shutil
        import time
        from ctypes import wintypes

        # ── battery: GetSystemPowerStatus; 255/flag-128 = no battery → None, never a fake %
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_uint32),
                        ("BatteryFullLifeTime", ctypes.c_uint32)]
        sps = SYSTEM_POWER_STATUS()
        battery: int | None = None
        on_ac = True
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
            if sps.BatteryLifePercent not in (255,) and sps.BatteryFlag != 128:
                battery = int(sps.BatteryLifePercent)
            on_ac = bool(sps.ACLineStatus == 1)

        # ── disk: the system drive, stdlib
        du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")

        # ── RAM: GlobalMemoryStatusEx
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                        ("ullAvailExtendedVirtual", ctypes.c_uint64)]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ram_percent = None
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            ram_percent = int(stat.dwMemoryLoad)

        # ── CPU: GetSystemTimes delta over a short sample (busy % of wall clock)
        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        get_times = ctypes.windll.kernel32.GetSystemTimes

        def ticks(ft) -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        cpu_percent = None
        if get_times(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            t0 = (ticks(idle), ticks(kernel), ticks(user))
            time.sleep(0.25)
            if get_times(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                t1 = (ticks(idle), ticks(kernel), ticks(user))
                total = (t1[1] + t1[2]) - (t0[1] + t0[2])
                busy = total - (t1[0] - t0[0])
                if total > 0:
                    cpu_percent = max(0, min(100, int(busy * 100 / total)))

        # ── network: InternetGetConnectedState (wininet) — internet reachability
        state = wintypes.DWORD()
        try:
            network_connected: bool | None = bool(
                ctypes.windll.Wininet.InternetGetConnectedState(ctypes.byref(state), 0))
        except (AttributeError, OSError):
            network_connected = None

        # v13.26.19: the extra fields the System Status page actually
        # reads (memory GB, disk %, uptime) — measured here, never derived
        # from a missing key downstream. None when the OS read failed.
        mem_total = int(stat.ullTotalPhys) if ram_percent is not None else None
        mem_used = int(stat.ullTotalPhys - stat.ullAvailPhys) if ram_percent is not None else None
        disk_percent = int(round((du.total - du.free) * 100 / du.total)) if du.total else None
        try:
            uptime_seconds = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        except Exception:  # noqa: BLE001
            uptime_seconds = None
        return {"battery_percent": battery, "on_ac": on_ac,
                "disk_free_bytes": int(du.free), "disk_total_bytes": int(du.total),
                "disk_percent": disk_percent,
                "ram_percent": ram_percent, "cpu_percent": cpu_percent,
                "memory_total_bytes": mem_total, "memory_used_bytes": mem_used,
                "uptime_seconds": uptime_seconds,
                "network_connected": network_connected, **_local_time_fields(),
                "checked_at": time.time()}


def _local_time_fields(now=None) -> dict:
    """v13.26.3 — device-local clock for get_system_status: the same local
    time the planner prompt carries, so a tool answer and a chat answer can
    never disagree (and neither is UTC on a Bangladesh-configured PC)."""
    from datetime import datetime

    n = now or datetime.now().astimezone()
    if n.tzinfo is None:
        n = n.astimezone()
    off = n.strftime("%z")
    off_fmt = f"UTC{off[:3]}:{off[3:]}" if len(off) == 5 else (n.tzname() or "local time")
    bengali = ""
    try:
        from ..bengali_calendar import bengali_date_text
        bengali = bengali_date_text(n)
    except Exception:  # noqa: BLE001 — a calendar aid, never a status gate
        bengali = ""
    return {"local_time": n.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": f"{n.tzname() or 'local time'} ({off_fmt})",
            "bengali_date": bengali}


def settings_uri(section: str | None) -> str:
    """Enum → fixed URI; **no section means Settings home** (`ms-settings:`).

    "open settings" without naming a page is a normal request, not an error: the
    caller opens Settings and the human navigates from there.
    """
    if section is None or section == "":
        return "ms-settings:"
    uri = SETTINGS_URIS.get(section)
    if uri is None:
        raise ToolFailed(f"unknown settings section {section!r}")
    return uri
