"""v13.4 — field-log fixes from the user's runtime.log of 2026-12-24.

The field report (Bangla, condensed): AURA "still cannot do internet search —
it says there is a network connection problem"; the self-diagnosis attempt
failed too; something about a "mechanical error" (যান্ত্রিক ত্রুটি) blocks both
the search and the diagnostics. The attached runtime-2.log proved three real
defects, each pinned here:

1. Every volume verb crashed with
   ``AttributeError: 'AudioDevice' object has no attribute 'Activate'`` —
   the pycaw we ship returns an AudioDevice wrapper (no .Activate, has
   .EndpointVolume); the backend still called the old API. The crash escaped
   as "unhandled error in ipc op=ToolInvoke" and the user heard it as the
   vague "mechanical error". It also broke the device self-test's volume
   check and the diagnosis path.
2. A UserCommand died at EXACTLY 90.0s with E_TIMEOUT — the desktop host asks
   for 240 s (bridge.rs deadline_ms_for, pinned by its own Rust tests) but the
   runtime's pipe worker clamped every dispatch to 90 s. A slow live search
   lives inside UserCommand, so the user heard "search is broken / network
   problem".
3. The search path itself could hang for minutes on a slow network: the
   OpenRouter provider allowed a 120 s timeout PER REQUEST (up to 4 requests)
   before falling back to DuckDuckGo's 18 s × 2 endpoints × 2 attempts.

Also fixed here: no timestamps in runtime.log (121k undated lines), no verb
names in the IPC log lines, no live audio probe in the doctor, and no log
rotation (8 MB, growing forever).
"""
import asyncio
import json
import pathlib
import sys
import time
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest  # noqa: E402

from myagent.api.ipc import Bridge, new_envelope  # noqa: E402
from myagent.api.server import MAX_DISPATCH_S, _envelope_dispatch_timeout  # noqa: E402
from myagent.errors import ToolFailed  # noqa: E402
from myagent.research import providers  # noqa: E402
from myagent.tools.system import PycawBackend, SystemControl  # noqa: E402


# ── 1. the pycaw API change (the "mechanical error") ─────────────────────────

class _FakeIface:
    _iid_ = object()


def _fake_pycaw(monkeypatch, speakers):
    """Install fake comtypes/pycaw modules exposing the given speakers object."""
    comtypes_mod = types.ModuleType("comtypes")
    comtypes_mod.CLSCTX_ALL = 0
    pycaw_mod = types.ModuleType("pycaw")
    pycaw_pycaw = types.ModuleType("pycaw.pycaw")

    class FakeAudioUtilities:
        @staticmethod
        def GetSpeakers():
            return speakers

    pycaw_pycaw.AudioUtilities = FakeAudioUtilities
    pycaw_pycaw.IAudioEndpointVolume = _FakeIface
    monkeypatch.setitem(sys.modules, "comtypes", comtypes_mod)
    monkeypatch.setitem(sys.modules, "pycaw", pycaw_mod)
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", pycaw_pycaw)


class _Endpoint:
    """What both pycaw APIs ultimately hand back — the volume interface."""

    def __init__(self):
        self.level = 0.5
        self.muted = False

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, value, _ctx):
        self.level = value

    def GetMute(self):
        return self.muted

    def SetMute(self, value, _ctx):
        self.muted = bool(value)


def test_pycaw_new_api_endpoint_volume_property(monkeypatch):
    """The shipped pycaw's AudioDevice wrapper: .EndpointVolume, no .Activate."""
    class AudioDevice:
        def __init__(self):
            self.EndpointVolume = _Endpoint()

    _fake_pycaw(monkeypatch, AudioDevice())
    b = PycawBackend()
    assert b.get_level() == 50
    b.set_level(80)
    assert b.get_level() == 80
    b.set_mute(True)
    assert b.get_mute() is True


def test_pycaw_old_api_activate_still_works(monkeypatch):
    """The older pycaw shape: raw IMMDevice with .Activate + QueryInterface."""
    class RawDevice:
        def __init__(self):
            self._ep = _Endpoint()

        def Activate(self, _iid, _ctx, _none):
            ep = self._ep

            class Activated:
                def QueryInterface(self, _iface):
                    return ep

            return Activated()

    _fake_pycaw(monkeypatch, RawDevice())
    b = PycawBackend()
    assert b.get_level() == 50


def test_pycaw_unknown_api_fails_honestly(monkeypatch):
    """Neither shape: a named ToolFailed, never a raw AttributeError."""
    class OddDevice:
        pass

    _fake_pycaw(monkeypatch, OddDevice())
    b = PycawBackend()
    with pytest.raises(ToolFailed) as exc:
        b.get_level()
    msg = str(exc.value)
    assert "EndpointVolume" in msg and "Activate" in msg and "OddDevice" in msg


def test_volume_verbs_crash_becomes_honest_error_in_run_with_recovery():
    """A raw backend crash must never escape as 'unhandled error in ipc op'."""
    from myagent.runtime import Task

    rt = _minimal_runtime()

    def boom(_verb, _args, approval=None):
        raise AttributeError("'AudioDevice' object has no attribute 'Activate'")

    rt.executor.execute = boom
    ev, err = rt._run_with_recovery(Task("t13400000000"), "get_volume", {}, risk_class="read")
    assert ev is None
    assert err is not None
    assert err["code"] == "E_TOOL_FAILED"
    assert "get_volume" in err["message"]
    assert "AttributeError" in err["message"]
    assert "Activate" in err["message"]


def _minimal_runtime():
    """The same shape test_runtime.py builds: real store, recorded provider."""
    from myagent.policy.policy import PolicyEngine
    from myagent.providers.router import FixtureProvider, Router
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    from myagent.tools.executor import Executor
    import tempfile

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aura-v134-"))
    docs = tmp / "Documents"
    docs.mkdir(exist_ok=True)
    fix = tmp / "plan.json"
    fix.write_text(json.dumps({"text": "{}", "model": "recorded"}), encoding="utf-8")
    store = Store(tmp / "aura.db", vault=Vault(b"k" * 32))
    eng = PolicyEngine(allow_roots=(docs.resolve(),))
    return Runtime(router=Router([FixtureProvider(fix)]), store=store, engine=eng,
                   executor=Executor(engine=eng, trash_dir=tmp / "trash"))


def test_bridge_call_turns_raw_handler_crash_into_honest_reply():
    """The pipe must never see a traceback: a crash is a reply envelope."""
    b = Bridge()

    @b.op("UserCommand")
    async def user_command(_payload):
        raise ValueError("backend exploded")

    env = new_envelope("UserCommand", {"text": "x", "lang": "en"}, b.token.value)
    reply = asyncio.run(b.call(env))
    assert reply["ok"] is False
    assert reply["error"]["code"] == "E_TOOL_FAILED"
    assert "ValueError" in reply["error"]["message"]
    assert "backend exploded" in reply["error"]["message"]


# ── 2. the 90 s dispatch clamp that murdered slow searches ───────────────────

def test_dispatch_ceiling_honors_the_desktop_240s():
    assert MAX_DISPATCH_S == 240.0
    big = json.dumps({"deadline_ms": 240_000}).encode()
    assert _envelope_dispatch_timeout(big) == 240.0
    small = json.dumps({"deadline_ms": 15_000}).encode()
    assert _envelope_dispatch_timeout(small) == 17.0


# ── 3. the search time budget ────────────────────────────────────────────────

def test_search_budget_exhaustion_is_an_honest_named_error():
    with providers.search_budget(2.0):
        providers._deadline = time.monotonic() - 1.0     # simulate: budget spent
        with pytest.raises(providers.SearchError) as exc:
            providers._remaining(18.0)
        assert "time budget" in str(exc.value)
    assert providers._deadline is None                    # always restored


def test_ddg_fetch_never_exceeds_the_budget(monkeypatch):
    import myagent.net as net

    seen = {}

    def fake_open(url, timeout):
        seen["timeout"] = timeout
        raise OSError("no route to host")

    monkeypatch.setattr(net, "https_open", fake_open)
    with providers.search_budget(10.0):
        with pytest.raises(providers.SearchError) as exc:
            providers._fetch("https://html.duckduckgo.com/html/?q=x")
    assert seen["timeout"] <= 18.0
    assert "search request failed" in str(exc.value)


def test_openrouter_request_caps_per_request_timeout(monkeypatch, tmp_path):
    import myagent.net as net

    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    seen = {}

    def fake_post(url, headers, body, timeout):
        seen["timeout"] = timeout
        return {"choices": [{"message": {"content": "ok", "annotations": []}}]}

    monkeypatch.setattr(net, "https_post_json", fake_post)
    prov = providers.OpenRouterProvider(api_key="k" * 12, endpoint="https://x.example/api/v1")
    with providers.search_budget(60.0):
        prov._request("m", "p", 3, use_tool=True)
    assert seen["timeout"] <= 25.0        # was 120 s per request — the 90 s killer


def test_openrouter_search_fails_honestly_when_budget_is_spent(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    prov = providers.OpenRouterProvider(api_key="k" * 12, endpoint="https://x.example/api/v1")
    with providers.search_budget(2.0):
        providers._deadline = time.monotonic() - 1.0
        with pytest.raises(providers.SearchError) as exc:
            prov.search("আবহাওয়া", news=False, max_results=5)
    assert "time budget" in str(exc.value)


def test_fetch_resilient_does_not_retry_past_the_budget(monkeypatch):
    import myagent.net as net

    calls = {"n": 0}

    def fake_open(_url, _timeout):
        calls["n"] += 1
        raise OSError("down")

    monkeypatch.setattr(net, "https_open", fake_open)
    with providers.search_budget(2.0):
        providers._deadline = time.monotonic() - 0.1     # spent: no retry room
        with pytest.raises(providers.SearchError):
            providers._fetch_resilient("https://example.com", attempts=2)
    assert calls["n"] <= 1                # the second hang is refused, not taken


# ── 4. the diagnosis can now SEE a broken audio backend ─────────────────────

def test_doctor_audio_live_names_a_crashing_backend(monkeypatch, tmp_path):
    import myagent.net as net
    from myagent.tools.doctor import doctor_report

    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setattr(net, "probe", lambda url, timeout=8.0: (True, "reachable"))

    class BadSystem:
        def get_volume(self):
            raise AttributeError("'AudioDevice' object has no attribute 'Activate'")

    class Ex:
        screen = None
        system = BadSystem()
        radio = None
        config = {}

    report = doctor_report(Ex(), None)
    by_name = {c["name"]: c for c in report["checks"]}
    assert "audio_live" in by_name
    assert by_name["audio_live"]["ok"] is False
    assert "AttributeError" in by_name["audio_live"]["detail"]
    assert "Activate" in by_name["audio_live"]["detail"]
    assert "audio_live" in report["problems"]


def test_doctor_audio_live_reads_a_working_backend(monkeypatch, tmp_path):
    import myagent.net as net
    from myagent.tools.doctor import doctor_report

    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setattr(net, "probe", lambda url, timeout=8.0: (True, "reachable"))

    class GoodSystem:
        def get_volume(self):
            return {"level": 42, "muted": False}

    class Ex:
        screen = None
        system = GoodSystem()
        radio = None
        config = {}

    report = doctor_report(Ex(), None)
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["audio_live"]["ok"] is True
    assert "42" in by_name["audio_live"]["detail"]


def test_system_control_get_volume_through_new_pycaw(monkeypatch):
    """End to end through the verb layer with the shipped pycaw shape."""
    class AudioDevice:
        def __init__(self):
            self.EndpointVolume = _Endpoint()

    _fake_pycaw(monkeypatch, AudioDevice())
    ctl = SystemControl(backend=PycawBackend())
    out = ctl.get_volume()
    assert out == {"level": 50, "muted": False}


# ── 5. log truth: timestamps + rotation + verb names ────────────────────────

def test_packaged_runtime_log_has_timestamps():
    src = (pathlib.Path(__file__).resolve().parents[1] / "runtime" / "packaged_entry.py"
           ).read_text(encoding="utf-8")
    assert "%(asctime)s" in src
    assert "levelname" in src


def test_ipc_log_line_names_verb_and_error_code():
    src = (pathlib.Path(__file__).resolve().parents[1] / "runtime" / "myagent" / "api" / "ipc.py"
           ).read_text(encoding="utf-8")
    assert 'verb=%s' in src or 'verb={verb}' in src or 'f" verb={verb}"' in src
    assert 'code=' in src


def test_sidecar_rotates_a_huge_runtime_log():
    src = (pathlib.Path(__file__).resolve().parents[1] / "apps" / "desktop" / "src-tauri" / "src" / "sidecar.rs"
           ).read_text(encoding="utf-8")
    assert "runtime.log.1" in src
    assert "5u64 * 1024 * 1024" in src
