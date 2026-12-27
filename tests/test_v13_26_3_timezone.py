"""v13.26.3 — the device's local time reaches the model.

Before this, no clock was ever injected into the planner prompt (or the
voice setup), so "কটা বাজে?" was answered by guessing — usually UTC.
The fix pins three delivery paths, all in the DEVICE timezone
(Asia/Dhaka, UTC+06:00 on the user's PC):

- ``build_messages`` carries a current-local-time block every turn;
- ``get_system_status`` reports ``local_time``/``timezone`` fields;
- the voice mint appends the frontend's device-time stamp (Rust side,
  covered by the voice.rs unit test on the Windows runner).
"""
import re
from datetime import datetime, timedelta, timezone

from myagent.providers.router import _local_time_block, build_messages
from myagent.tools.status import _local_time_fields

# Fixed +06:00 named like the zone: no tzdata needed (the Windows CI
# runner has none); production code uses the OS local zone via astimezone().
DHAKA = timezone(timedelta(hours=6), name="Asia/Dhaka (BST)")
FIXED = datetime(2026, 12, 27, 16, 45, 30, tzinfo=DHAKA)


def test_local_time_block_uses_the_given_timezone():
    block = _local_time_block(FIXED)
    assert FIXED.strftime("%A, %d %B %Y, %I:%M %p") in block
    assert "UTC+06:00" in block
    assert "never guess" in block


def test_local_time_block_defaults_to_device_local():
    block = _local_time_block()
    assert "Current local time on the user's device:" in block
    assert re.search(r"UTC[+-]\d\d:\d\d", block)


def test_planner_system_prompt_carries_local_time():
    msgs = build_messages("কটা বাজে?", tools=[])
    assert "Current local time on the user's device:" in msgs[0].content


def test_status_local_time_fields():
    fields = _local_time_fields(FIXED)
    assert fields["local_time"] == "2026-12-27 16:45:30"
    assert "UTC+06:00" in fields["timezone"]
