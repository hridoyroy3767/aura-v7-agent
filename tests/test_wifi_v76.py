"""v7.6 — Wi-Fi: see the networks, join a saved one, with Windows as the source of truth.

Contract facts pinned here:
- `list_wifi_networks` (R0) parses real netsh output — tested with fixtures, no Windows.
- `connect_wifi` (R2) joins SAVED profiles only; passwords never enter this codebase.
- ssid validation and loud failures without a backend; local intents map the phrases.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "runtime"))

from myagent.errors import ToolFailed                          # noqa: E402
from myagent.tools import radio as radio_mod                   # noqa: E402
from myagent.tools.executor import TOOLS, Executor             # noqa: E402
from myagent.tools.radio import RadioControl                   # noqa: E402

NETWORKS_OUTPUT = """\
Interface name : Wi-Fi
There are 3 networks currently visible.

SSID 1 : home-wifi
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:ff
     Signal             : 88%
     Radio type         : 802.11n

SSID 2 : Airtel-5G
    Network type            : Infrastructure
    Authentication          : WPA3-Personal
    Signal             : 55%

SSID 3 : 
    Network type            : Infrastructure
"""

INTERFACES_OUTPUT = """\
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Realtek Wireless
    State                  : connected
    SSID                   : home-wifi
    Protocol               : Wi-Fi 4
"""

PROFILES_OUTPUT = """\
Profiles on interface Wi-Fi:

Group policy profiles (read only)
---------------------------------
    <None>

User profiles
-------------
    All User Profile     : home-wifi
    All User Profile     : Airtel-5G
"""


class FakeRadioBackend:
    def __init__(self, connected="home-wifi", profiles=("home-wifi", "Airtel-5G"), fail=False):
        self.connected = connected
        self.profiles = list(profiles)
        self.fail = fail

    def list_networks(self):
        return {"networks": [{"ssid": "home-wifi", "signal": "88%", "security": "WPA2-Personal"}],
                "connected_ssid": self.connected, "count": 1, "source": "netsh wlan show networks"}

    def connect(self, ssid):
        if self.fail:
            raise ToolFailed("netsh wlan connect refused (exit 1)")
        if not any(p.casefold() == ssid.casefold() for p in self.profiles):
            raise ToolFailed(f"saved profile not found for {ssid!r}")
        self.connected = ssid
        return {"ssid": ssid, "connected": True, "connected_ssid": ssid,
                "source": "netsh wlan connect + show interfaces", "note": ""}


def test_netsh_parsers_read_the_fixture_outputs_exactly():
    rows = radio_mod._parse_networks(NETWORKS_OUTPUT)
    assert [r["ssid"] for r in rows] == ["home-wifi", "Airtel-5G"]   # hidden row dropped
    assert rows[0]["signal"] == "88%" and rows[0]["security"] == "WPA2-Personal"
    assert rows[1]["security"] == "WPA3-Personal"
    assert radio_mod._parse_interfaces(INTERFACES_OUTPUT) == "home-wifi"
    profiles = radio_mod._parse_profiles(PROFILES_OUTPUT)
    assert profiles == ["home-wifi", "Airtel-5G"]


def test_radio_control_never_fakes_and_validates_the_ssid():
    try:
        RadioControl(backend=None).list_networks()
    except ToolFailed as exc:
        assert "netsh" in str(exc) or "Windows" in str(exc)
    else:
        raise AssertionError("no backend must fail loudly")
    rc = RadioControl(backend=FakeRadioBackend())
    for bad in ("", "x" * 33, 123, "bad\nssid"):
        try:
            rc.connect(bad)
        except ToolFailed:
            pass
        else:
            raise AssertionError(f"ssid {bad!r} must be refused")


def test_connect_wifi_joins_saved_profile_and_reads_back():
    fake = FakeRadioBackend()
    out = RadioControl(backend=fake).connect("home-wifi")
    assert out["ssid"] == "home-wifi" and out["connected"] is True
    assert out["connected_ssid"] == "home-wifi"    # Windows' own answer, not the request echoed
    try:
        RadioControl(backend=FakeRadioBackend()).connect("not-saved")
    except ToolFailed as exc:
        assert "saved profile" in str(exc)
    else:
        raise AssertionError("an unknown profile must fail, never join silently")
    try:
        RadioControl(backend=FakeRadioBackend(fail=True)).connect("home-wifi")
    except ToolFailed as exc:
        assert "refused" in str(exc)
    else:
        raise AssertionError("a refused netsh must surface as a failure")


def test_executor_routes_wifi_verbs_through_the_radio_backend():
    ex = Executor(radio=RadioControl(backend=FakeRadioBackend()))
    listed = TOOLS["list_wifi_networks"](ex, {})
    assert listed["count"] == 1 and listed["connected_ssid"] == "home-wifi"
    joined = TOOLS["connect_wifi"](ex, {"ssid": "Airtel-5G"})
    assert joined["connected"] is True and joined["ssid"] == "Airtel-5G"


def test_wifi_local_intents_and_their_negatives():
    from myagent.orchestration.local_intents import local_plan
    for text, verb, args in [
        ("কোন কোন ওয়াইফাই আছে", "list_wifi_networks", {}),
        ("ওয়াইফাই নেটওয়ার্কগুলো দেখাও", "list_wifi_networks", {}),
        ("ঘরের ওয়াইফাইতে কানেক্ট করো", "connect_wifi", {"ssid": "ঘরের"}),
        ("home wifi তে কানেক্ট করো", "connect_wifi", {"ssid": "home"}),
    ]:
        plan = local_plan(text)
        assert plan is not None, text
        assert plan.steps[0].verb == verb and plan.steps[0].args == args, text
    # preserved shapes: bare connect = the settings flow; negation disarms everything
    bare = local_plan("ওয়াইফাই কানেকশন করো")
    assert bare is not None and [s.verb for s in bare.steps] == ["open_windows_settings", "set_wifi_state"]
    for text in ["ওয়াইফাই তে কানেক্ট করো না", "কোন ওয়াইফাই নেই"]:
        plan = local_plan(text)
        assert plan is None, text
