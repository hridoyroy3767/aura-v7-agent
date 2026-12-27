"""v13.26.4 — one log file per agent session (start -> stop).

Starting a session creates ``logs/session-<date>_<time>.log`` under the
AURA home with a start banner (local date/time + timezone, version, pid);
records logged during the session land in that one file; stopping writes
an end banner with the duration and closes it. Started/stopped are
idempotent, filename collisions get a numeric suffix, and logging
failures never break the boot itself.
"""
import logging
from datetime import datetime, timedelta, timezone

import pytest

from myagent import session_log

DHAKA = timezone(timedelta(hours=6), name="Asia/Dhaka (BST)")
T0 = datetime(2026, 12, 27, 16, 45, 30, tzinfo=DHAKA)
T1 = datetime(2026, 12, 27, 16, 52, 5, tzinfo=DHAKA)


@pytest.fixture(autouse=True)
def _clean(_=None):
    yield
    session_log.stop_session_log()


def test_session_file_created_with_start_banner(tmp_path):
    path = session_log.start_session_log(home=tmp_path, now=T0)
    assert path is not None
    assert path.name == "session-2026-12-27_164530.log"
    assert path.parent.name == "logs"
    text = path.read_text(encoding="utf-8")
    assert "=== AURA session start 2026-12-27 16:45:30 Asia/Dhaka (BST) (UTC+06:00) ===" in text
    assert "version" in text and "pid" in text


def test_records_during_session_land_in_the_one_file(tmp_path):
    path = session_log.start_session_log(home=tmp_path, now=T0)
    logging.getLogger("aura.test").info("hello session")
    session_log.stop_session_log(now=T1)
    # v13.26.9: a clean stop renames the file to carry BOTH ends of the session
    final = path.with_name("session-2026-12-27_164530_to-165205.log")
    assert final.exists() and not path.exists()
    text = final.read_text(encoding="utf-8")
    assert "hello session" in text
    assert "=== AURA session end 2026-12-27 16:52:05" in text


def test_start_and_stop_are_idempotent(tmp_path):
    first = session_log.start_session_log(home=tmp_path, now=T0)
    second = session_log.start_session_log(home=tmp_path, now=T1)
    assert first == second
    assert session_log.current_session_log() == first
    session_log.stop_session_log(now=T1)
    assert session_log.current_session_log() is None
    session_log.stop_session_log(now=T1)  # must not raise


def test_same_second_collision_gets_suffix(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "session-2026-12-27_164530.log").write_text("", encoding="utf-8")
    path = session_log.start_session_log(home=tmp_path, now=T0)
    assert path.name == "session-2026-12-27_164530_2.log"
    assert path.exists()


def test_next_session_is_a_new_file(tmp_path):
    first = session_log.start_session_log(home=tmp_path, now=T0)
    session_log.stop_session_log(now=T1)
    second = session_log.start_session_log(
        home=tmp_path, now=datetime(2026, 12, 28, 9, 0, 0, tzinfo=DHAKA))
    assert second.name == "session-2026-12-28_090000.log"
    assert first != second
