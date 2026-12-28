"""v13.26.19 — System Status readings are real measurements, per field.

The screenshot audit (v13.26.11 build) showed CPU/Memory/Disk as "—" and
Memory could NEVER show a value: the Windows backend reported
``ram_percent`` + a memory load, but no used/total bytes, while the
frontend read absent ``memory_percent``/``memory_used_gb`` keys. Pins:

- the Windows backend snapshot now carries memory_total_bytes /
  memory_used_bytes / disk_percent / uptime_seconds (source pins — the
  backend is Windows-only, so the sandbox pins the source contract);
- StatusProbe passes backend extras through untouched and adds honest
  per-process network counters (ints when psutil can read them, else None);
- a backend that omits a required key still fails loudly (no silent {}.);
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.tools.status import StatusProbe  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STATUS_PY = (ROOT / "runtime/myagent/tools/status.py").read_text(encoding="utf-8")


class _FakeBackend:
    """Mirrors the v13.26.19 Windows backend shape (no frontend-only keys)."""

    def snapshot(self):
        return {"battery_percent": 80, "on_ac": True,
                "disk_free_bytes": 500_000_000_000,
                "disk_total_bytes": 1_000_000_000_000,
                "disk_percent": 50,
                "ram_percent": 34, "cpu_percent": 12,
                "memory_total_bytes": 16_000_000_000,
                "memory_used_bytes": 5_400_000_000,
                "uptime_seconds": 3600,
                "network_connected": True, "checked_at": 123.0}


def test_windows_backend_measures_memory_bytes_disk_percent_uptime():
    # Source pins: the readings must be taken in the backend itself.
    assert "memory_total_bytes" in STATUS_PY
    assert "memory_used_bytes" in STATUS_PY
    assert "ullTotalPhys" in STATUS_PY and "ullAvailPhys" in STATUS_PY
    assert '"disk_percent": disk_percent' in STATUS_PY
    assert "GetTickCount64" in STATUS_PY


def test_snapshot_passes_backend_extras_through():
    data = StatusProbe(_FakeBackend()).snapshot()
    assert data["memory_total_bytes"] == 16_000_000_000
    assert data["memory_used_bytes"] == 5_400_000_000
    assert data["disk_percent"] == 50
    assert data["uptime_seconds"] == 3600
    assert data["ram_percent"] == 34


def test_snapshot_adds_honest_network_counters():
    data = StatusProbe(_FakeBackend()).snapshot()
    for key in ("net_sent_bytes", "net_recv_bytes"):
        assert key in data
        value = data[key]
        assert value is None or (isinstance(value, int) and value >= 0)


def test_missing_required_key_still_fails_loudly():
    class _Broken:
        def snapshot(self):
            return {"battery_percent": 80}  # everything else missing

    try:
        StatusProbe(_Broken()).snapshot()
    except Exception as exc:  # noqa: BLE001 — ToolFailed expected
        assert "status backend returned no" in str(exc)
    else:
        raise AssertionError("snapshot() must refuse an incomplete backend")
