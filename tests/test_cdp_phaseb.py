"""CDP Phase B (v13.26.31) — launch-with-consent for the debugging Chrome.

The launcher is tested with injected popen/probe/sleep doubles (no real
Chrome in the sandbox); the executor handler is tested with the allow-list
path resolution monkeypatched to a fixture "chrome.exe" argv recorder.
What is NOT faked: argv construction (loopback bind + separate profile),
the already-attached short-circuit, the bounded probe loop, the loud
timeout refusal, and the backend probe-cache reset.
"""
from __future__ import annotations

import pytest

from myagent.errors import ToolFailed
from myagent.tools.browser_cdp import (CdpBackend, cdp_launch_args,
                                       default_cdp_profile_dir,
                                       launch_cdp_chrome)

WS = {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/x",
      "Browser": "Chrome/136.0"}


class _FakeProc:
    pid = 4242


def _recorder():
    calls = []

    def popen(argv, **kw):
        calls.append((argv, kw))
        return _FakeProc()

    return calls, popen


def test_launch_args_are_loopback_and_separate_profile():
    args = cdp_launch_args("P", 9333)
    assert "--remote-debugging-port=9333" in args
    assert "--remote-debugging-address=127.0.0.1" in args
    assert "--user-data-dir=P" in args
    assert default_cdp_profile_dir().endswith(".aura/cdp-profile") or \
        "cdp-profile" in default_cdp_profile_dir()


def test_already_attached_launches_nothing():
    calls, popen = _recorder()
    out = launch_cdp_chrome("chrome.exe", port=9222, popen=popen,
                            probe=lambda p: WS, sleep=lambda s: None)
    assert out["launched"] is False and out["already_attached"] is True
    assert out["browser"] == "Chrome/136.0"
    assert calls == []


def test_launch_then_probe_answers():
    calls, popen = _recorder()
    answers = iter([None, None, WS])     # miss, miss, answer
    out = launch_cdp_chrome(
        "C:\\Chrome\\chrome.exe", profile_dir="prof", port=9222,
        url="https://example.com/page",
        popen=popen, probe=lambda p: next(answers), sleep=lambda s: None,
        attempts=5, interval_s=0.01)
    assert out["launched"] is True and out["pid"] == 4242
    argv, kw = calls[0]
    assert argv[0] == "C:\\Chrome\\chrome.exe"
    assert "--remote-debugging-port=9222" in argv
    assert "--remote-debugging-address=127.0.0.1" in argv
    assert "--user-data-dir=prof" in argv
    assert argv[-1] == "https://example.com/page"
    assert kw["shell"] is False


def test_launch_timeout_is_loud_and_bounded():
    calls, popen = _recorder()
    sleeps = []
    with pytest.raises(ToolFailed, match="did not answer"):
        launch_cdp_chrome("chrome.exe", popen=popen, probe=lambda p: None,
                          sleep=lambda s: sleeps.append(s),
                          attempts=3, interval_s=0.01)
    assert sleeps == [0.01, 0.01, 0.01] and len(calls) == 1


def test_bad_url_scheme_refused_before_launch():
    calls, popen = _recorder()
    with pytest.raises(ToolFailed, match="http"):
        launch_cdp_chrome("chrome.exe", url="file:///etc/passwd",
                          popen=popen, probe=lambda p: None,
                          sleep=lambda s: None)
    assert calls == []


def test_popen_failure_is_named():
    def boom(argv, **kw):
        raise OSError("no such file")
    with pytest.raises(ToolFailed, match="could not start Chrome"):
        launch_cdp_chrome("missing-chrome.exe", popen=boom,
                          probe=lambda p: None, sleep=lambda s: None,
                          attempts=1)


def test_backend_reset_probe_clears_cooldown():
    backend = CdpBackend()
    backend._probe_failed_at = 123.0
    backend._version = WS
    backend.reset_probe()
    assert backend._probe_failed_at == 0.0 and backend._version is None


def test_executor_handler_resolves_allowlisted_chrome_and_resets(monkeypatch, tmp_path):
    """End-to-end handler shape without a real Chrome: allow-list path is
    monkeypatched, the launch probe answers on the second poll."""
    import myagent.tools.apps as apps
    import myagent.tools.browser_cdp as cdp
    from myagent.policy.policy import PolicyEngine, load_registry
    from myagent.tools.browser import Browser
    from myagent.tools.executor import Executor

    monkeypatch.setattr(apps, "installed_path",
                        lambda spec: "C:\\Fake\\chrome.exe")
    answers = iter([None, None, WS])
    monkeypatch.setattr(cdp, "probe_cdp", lambda port=None, **kw: next(answers))
    launched = {}

    class _Proc:
        pid = 777

    def fake_popen(argv, **kw):
        launched["argv"] = argv
        return _Proc()

    import subprocess as sp
    monkeypatch.setattr(sp, "Popen", fake_popen)

    backend = CdpBackend()
    backend._probe_failed_at = 999.0      # pretend a failed probe just happened
    ex = Executor(engine=PolicyEngine())
    ex.browser = Browser(backend=backend)
    monkeypatch.setattr(cdp.time, "sleep", lambda s: None)

    out = ex.execute("open_cdp_chrome", {})
    assert out.ok and out.data["launched"] is True
    assert out.data["already_attached"] is False
    assert out.data["pid"] == 777
    assert launched["argv"][0] == "C:\\Fake\\chrome.exe"
    assert any(str(a).startswith("--remote-debugging-port=") for a in launched["argv"])
    # the backend forgot its failed-probe cooldown → next read re-probes now
    assert backend._probe_failed_at == 0.0

    # policy: R1 launch verb is ALLOW outright with a valid contract spec
    engine = PolicyEngine()
    registry = load_registry()
    assert registry["open_cdp_chrome"]["verdict"] == "ALLOW"
    assert engine.decide("open_cdp_chrome", {}).verdict.name == "ALLOW"
    assert engine.decide("open_cdp_chrome", {"url": "https://x.example.co"}).verdict.name == "ALLOW"
