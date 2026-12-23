"""v7.9 reliability layer: locale-tolerant netsh, local chatter, app intent, doctor.

Regression tests for the laptop failures: Bengali-Windows netsh output, plain
"hi" timing out on a provider round-trip, open_app without a model, and the
diagnostic report that names the missing piece instead of a bare error code.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime" / "myagent" / "agent"))

from myagent.orchestration.local_intents import local_plan  # noqa: E402
from myagent.tools.doctor import doctor_report  # noqa: E402
from myagent.tools.radio import _parse_interfaces, _parse_networks, _parse_profiles  # noqa: E402

BN_NETWORKS = """\
Interface name : Wi-Fi
There are 2 networks currently visible.

SSID 1 : Antor_Roy_5G
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:ff
     সিগন্যাল             : 82%
     Radio type            : 802.11n

SSID 2 : OfficeNet
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : 11:22:33:44:55:66
     সিগন্যাল             : 40%
"""

BN_INTERFACES = """\
Interface name : Wi-Fi
    বর্ণনা                  : Realtek Wi-Fi
    GUID                    : 1234
    স্টেট                  : connected
    SSID                   : Antor_Roy_5G
    প্রোফাইল               : Antor_Roy_5G
"""

BN_PROFILES = """\
User profiles
-------------
    সব ব্যবহারকারী প্রোফাইল     : Antor_Roy_5G
    সব ব্যবহারকারী প্রোফাইল     : OfficeNet
"""


def test_netsh_parsers_understand_bengali_windows():
    rows = _parse_networks(BN_NETWORKS)
    assert [r["ssid"] for r in rows] == ["Antor_Roy_5G", "OfficeNet"]
    assert rows[0]["signal"] == "82%"
    assert rows[0]["security"] == "WPA2-Personal"
    assert _parse_interfaces(BN_INTERFACES) == "Antor_Roy_5G"
    assert _parse_profiles(BN_PROFILES) == ["Antor_Roy_5G", "OfficeNet"]


def test_bssid_lines_never_start_a_new_network():
    rows = _parse_networks(BN_NETWORKS)
    assert len(rows) == 2                       # BSSID colons did not split blocks


def test_chatter_answers_locally_and_never_hijacks_commands():
    for q in ("hi", "হাই", "কেমন আছো", "ধন্যবাদ"):
        plan = local_plan(q)
        assert plan is not None and plan.question and not plan.steps
    cmd = local_plan("হাই নোটপ্যাড খোলো")              # a command stays a command
    assert cmd is not None and cmd.steps and not cmd.question
    assert cmd.steps[0].verb == "open_app"


def test_app_intent_opens_apps_without_a_model():
    plan = local_plan("chrome খোলো")
    assert plan is not None and plan.steps[0].verb == "open_app"
    assert plan.steps[0].args == {"exe_id": "chrome"}
    assert local_plan("নোটপ্যাড খোলো").steps[0].args == {"exe_id": "notepad"}


def test_diagnostic_intent_runs_the_doctor():
    plan = local_plan("ডায়াগনস্টিক চালাও")
    assert plan is not None and plan.steps[0].verb == "system_doctor"


def test_doctor_names_the_missing_pieces(monkeypatch):
    monkeypatch.setenv("AURA_HOME", str(Path(__file__).parent / "work-v74" / "doctor-home"))
    ex = SimpleNamespace(screen=None, system=None, radio=None, config={"gemini.api_key": "set"})
    report = doctor_report(ex)
    assert report["ok"] is False
    assert "capture" in report["problems"]          # screenshot backend missing
    assert "audio" in report["problems"]
    by_name = {c["name"]: c for c in report["checks"]}
    assert "not wired" in by_name["capture"]["detail"]   # the exact reason
    assert "problem(s)" in report["summary"]


def test_doctor_is_registered_everywhere():
    from myagent.tools.executor import TOOLS
    assert "system_doctor" in TOOLS
    import json
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "contracts" / "tools.schema.json").read_text(encoding="utf-8"))
    assert "system_doctor" in schema["properties"]["verb"]["enum"]
    model = json.loads((root / "review_assets" / "AURA_v7_model.json").read_text(encoding="utf-8"))
    assert any(t["verb"] == "system_doctor" for t in model["tools"])
