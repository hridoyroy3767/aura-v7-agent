"""v7.9.2: named browser profiles — "হৃদয়রায় প্রোফাইলে ক্রোম খোলো" opens THE logged-in
profile the user means.

`resolve_profile_dir` is a pure function over the browser's own `Local State` file
(profile.info_cache: name → directory), so the name-mapping contract is testable
off-Windows. The launcher only passes the resulting `--profile-directory=` flag —
still no shell, no user-controlled path. A missing profile is a loud ToolFailed that
lists the names that exist, never a silent launch into "Default".
"""
import json

import pytest

from myagent.errors import AuraError, Code, ToolFailed
from myagent.policy.policy import PolicyEngine
from myagent.tools.apps import AppLauncher, browser_profile_arg, resolve_profile_dir
from myagent.tools.executor import Executor


def _write_local_state(root, profiles):
    """profiles: {directory: display name} → a Chrome-style Local State file."""
    import pathlib
    root = pathlib.Path(root)
    (root / "Google" / "Chrome" / "User Data").mkdir(parents=True, exist_ok=True)
    state = {"profile": {"info_cache": {d: {"name": n} for d, n in profiles.items()}}}
    (root / "Google" / "Chrome" / "User Data" / "Local State").write_text(
        json.dumps(state), encoding="utf-8")


PROFILES = {"Default": "Person 1", "Profile 4": "হৃদয় রায়", "Profile 2": "Work"}


def test_exact_profile_name_maps_to_its_directory(tmp_path):
    _write_local_state(tmp_path, PROFILES)
    root = str(tmp_path / "Google" / "Chrome" / "User Data")
    assert resolve_profile_dir(root, "হৃদয় রায়") == "Profile 4"
    assert resolve_profile_dir(root, "work") == "Profile 2"       # case-insensitive


def test_partial_profile_name_still_finds_the_profile(tmp_path):
    _write_local_state(tmp_path, {**PROFILES, "Profile 7": "Hridoy Roy"})
    root = str(tmp_path / "Google" / "Chrome" / "User Data")
    assert resolve_profile_dir(root, "hridoy") == "Profile 7"     # Latin substring
    assert resolve_profile_dir(root, "রায়") == "Profile 4"        # Bangla substring


def test_unknown_profile_refuses_and_lists_what_exists(tmp_path):
    _write_local_state(tmp_path, PROFILES)
    root = str(tmp_path / "Google" / "Chrome" / "User Data")
    with pytest.raises(ToolFailed) as e:
        resolve_profile_dir(root, "Romana")
    assert "not found" in str(e.value)
    assert "হৃদয় রায়" in str(e.value) and "Work" in str(e.value)   # names, not dirs


def test_missing_local_state_is_a_loud_refusal(tmp_path):
    with pytest.raises(ToolFailed) as e:
        resolve_profile_dir(str(tmp_path), "হৃদয় রায়")
    assert "no browser profiles" in str(e.value)


def test_browser_profile_arg_builds_the_launch_flag(tmp_path, monkeypatch):
    _write_local_state(tmp_path, PROFILES)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert browser_profile_arg("chrome", "হৃদয় রায়") == ["--profile-directory=Profile 4"]


def test_browser_profile_arg_firefox_uses_the_name_and_others_refuse():
    assert browser_profile_arg("firefox", "Work") == ["-P", "Work"]
    with pytest.raises(ToolFailed):
        browser_profile_arg("notepad", "Work")


class RecordingLauncher:
    def __init__(self):
        self.specs = []

    def launch(self, exe_id, spec):
        self.specs.append(spec)
        return {"exe_id": exe_id, "pid": 4242, "path": spec["path"],
                "window_title": "Chrome", "launched": True}

    def start_uri(self, uri):
        return {"uri": uri, "shell_accepted": True}


def test_open_app_profile_rides_the_spec_copy_not_the_allow_list(tmp_path, monkeypatch):
    _write_local_state(tmp_path, PROFILES)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    rec = RecordingLauncher()
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  launcher=AppLauncher(backend=rec))
    ev = ex.execute("open_app", {"exe_id": "chrome", "profile": "হৃদয় রায়"})
    assert ev.data["launched"] is True
    assert rec.specs[-1]["profile"] == "হৃদয় রায়"
    assert rec.specs[-1]["profile_args"] == ["--profile-directory=Profile 4"]

    from myagent.tools.apps import ALLOW                      # …and the list itself
    assert "profile" not in ALLOW["chrome"]                   # never mutated

    ev2 = ex.execute("open_app", {"exe_id": "notepad"})
    assert "profile" not in rec.specs[-1]


def test_open_app_unknown_profile_name_refuses_before_launching(tmp_path, monkeypatch):
    _write_local_state(tmp_path, PROFILES)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    rec = RecordingLauncher()
    ex = Executor(engine=eng, trash_dir=tmp_path / "trash",
                  launcher=AppLauncher(backend=rec))
    with pytest.raises(AuraError) as e:
        ex.execute("open_app", {"exe_id": "chrome", "profile": "Romana"})
    assert e.value.code is Code.E_TOOL_FAILED
    assert rec.specs == []                                    # nothing launched
