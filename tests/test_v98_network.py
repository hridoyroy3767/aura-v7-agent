"""v9.8 field fixes — network truth, live provider config, pipe-storm guard.

Field report (2026-12-23): every YouTube/website action answered "network
connection error or YouTube configuration" while the log showed ZERO failed
ToolInvoke. Causes pinned here:

1. the frozen runtime never passed certifi's CA bundle (classic frozen SSL
   failure) and could not say WHAT failed;
2. the settings page's Endpoint / Model ID / Timeout options were stored and
   displayed but never reached the runtime — only the API key ever did;
3. the named-pipe worker stormed 97,522 log lines when another process owned
   the pipe name (double-spawned runtime zombies).
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import socket
import ssl
import urllib.error

import pytest

from myagent import net
from myagent.providers import router


# ── 1. the one https door: certifi trust store + honest classification ───────
def test_ssl_context_is_an_sslcontext():
    ctx = net.ssl_context()
    assert isinstance(ctx, ssl.SSLContext)


def test_https_open_passes_a_context_to_urlopen(monkeypatch):
    seen = {}

    class _Resp:
        status = 200
        def read(self): return b"body"
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None, context=None):
        seen["timeout"] = timeout
        seen["context"] = context
        return _Resp()

    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    assert net.https_open("https://example.com/x", 7.0) == b"body"
    assert seen["timeout"] == 7.0
    assert isinstance(seen["context"], ssl.SSLContext)


def test_https_post_json_posts_json_and_parses(monkeypatch):
    seen = {}

    class _Resp:
        def read(self, n=None): return json.dumps({"choices": [{"message": {"content": "hi"}}]}).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None, context=None):
        seen["url"] = req.full_url
        seen["body"] = json.loads(req.data.decode())
        seen["auth"] = req.get_header("Authorization")
        return _Resp()

    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    out = net.https_post_json("https://api.example/v1/chat/completions",
                              {"authorization": "Bearer k"}, {"model": "m"}, 9.0)
    assert out["choices"][0]["message"]["content"] == "hi"
    assert seen["url"].endswith("/chat/completions")
    assert seen["body"] == {"model": "m"}
    assert seen["auth"] == "Bearer k"


def test_classify_network_error_names_the_real_cause():
    assert "SSL certificate check failed" in net.classify_network_error(
        ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED"))
    assert "DNS lookup failed" in net.classify_network_error(
        socket.gaierror(11001, "getaddrinfo failed"))
    assert "timed out" in net.classify_network_error(TimeoutError("timed out"))
    assert "proxy" in net.classify_network_error(
        urllib.error.URLError("cannot connect via proxy 10.0.0.1:8080"))
    assert "refused" in net.classify_network_error(ConnectionRefusedError("refused"))
    assert "HTTP error (404)" in net.classify_network_error(
        urllib.error.HTTPError("https://x", 404, "nf", {}, None))
    assert net.classify_network_error(RuntimeError("odd"))  # never empty


def test_probe_reports_ok_and_classified_failure(monkeypatch):
    monkeypatch.setattr(net, "https_open", lambda url, timeout: b"ok")
    assert net.probe("https://a.example") == (True, "reachable")

    def boom(url, timeout):
        raise ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED")
    monkeypatch.setattr(net, "https_open", boom)
    ok, detail = net.probe("https://a.example")
    assert ok is False and "SSL certificate check failed" in detail


# ── 2. the settings options reach the runtime, live ─────────────────────────
def _aura_home(monkeypatch, tmp_path, cfg: dict | None):
    home = tmp_path / ".aura"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("AURA_HOME", str(home))
    cfg_file = home / "provider_config.json"
    if cfg is not None:
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
    elif cfg_file.exists():
        cfg_file.unlink()          # same dir every call — stale files lie
    router._CONFIG_CACHE.clear()
    return home


def test_provider_config_reads_and_caches_the_settings_file(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"endpoint": "https://x.example/v1", "modelId": "m1",
                                       "timeoutSeconds": 42})
    cfg = router.provider_config()
    assert cfg["endpoint"] == "https://x.example/v1"
    # v9.9: 42 sits below the 60s floor — the effective value IS the floor
    assert router.config_timeout(90.0) == 60.0


def test_config_timeout_is_clamped_never_absurd(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"timeoutSeconds": 6})     # user's own value
    assert router.config_timeout(90.0) == 60.0                   # v9.9 floor: their
    # network needs 25-35s+ per call (their own log) — v9.8's 10s floor guaranteed
    # E_TIMEOUT; 60s keeps slow-but-working connections alive
    _aura_home(monkeypatch, tmp_path, {"timeoutSeconds": 9999})
    assert router.config_timeout(90.0) == 180.0                  # v9.9 ceiling
    _aura_home(monkeypatch, tmp_path, {"timeoutSeconds": "nonsense"})
    assert router.config_timeout(77.0) == 77.0                   # falls back
    _aura_home(monkeypatch, tmp_path, None)
    assert router.provider_config() == {}                        # missing file = normal
    _aura_home(monkeypatch, tmp_path, None)
    assert router.provider_config() == {}                        # missing file = normal


def test_openai_compat_provider_uses_configured_endpoint_model_timeout(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
                                       "modelId": "models/gemini-3.5-flash-lite", "timeoutSeconds": 33})
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    p = router.OpenAiCompatProvider()
    assert p.configured() is True
    assert p.model == "gemini-3.5-flash-lite"   # v9.9: 'models/' prefix stripped —
    # the user's own configured id, the form Google's endpoints actually accept
    assert p.timeout == 60.0                     # v9.9: floor, from their 33
    seen = {}

    def fake_post(url, headers, payload, timeout):
        seen.update(url=url, headers=headers, payload=payload, timeout=timeout)
        return {"choices": [{"message": {"content": "উত্তর"}}]}

    monkeypatch.setattr(net, "https_post_json", fake_post)
    out = asyncio.run(p.complete([router.Message(role="user", content="hi")]))
    assert out.text == "উত্তর"
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer secret-key"
    assert seen["payload"]["model"] == "gemini-3.5-flash-lite"
    assert seen["timeout"] == 60.0


def test_openai_compat_provider_retries_once_then_classifies(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"endpoint": "https://x.example", "modelId": "m"})
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    p = router.OpenAiCompatProvider()
    tries = {"n": 0}

    def flaky(url, headers, payload, timeout):
        tries["n"] += 1
        if tries["n"] == 1:
            raise TimeoutError("timed out")
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(net, "https_post_json", flaky)
    out = asyncio.run(p.complete([router.Message(role="user", content="hi")]))
    assert out.text == "ok" and tries["n"] == 2

    def dead(url, headers, payload, timeout):
        raise socket.gaierror(11001, "getaddrinfo failed")
    monkeypatch.setattr(net, "https_post_json", dead)
    with pytest.raises(router.ProviderUnavailable) as exc:
        asyncio.run(p.complete([router.Message(role="user", content="hi")]))
    assert "DNS lookup failed" in str(exc.value)
    assert exc.value.retryable is True


def test_build_providers_prefers_the_configured_endpoint_first(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"endpoint": "https://x.example", "modelId": "m"})
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    names = [p.name for p in router.build_providers()]
    assert names[0] == "openai-compat"
    assert "gemini" in names and "grok" in names

    _aura_home(monkeypatch, tmp_path, None)   # nothing configured → old behaviour
    names = [p.name for p in router.build_providers()]
    assert names == ["gemini", "grok"]


def test_native_gemini_calls_go_through_certifi_and_config_timeout(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"timeoutSeconds": 33})
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    import urllib.request
    seen = {}

    class _Resp:
        def read(self, n=None): return b'{"candidates":[{"content":{"parts":[{"text":"t"}]}}]}'
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None, context=None):
        seen["timeout"] = timeout
        seen["context"] = context
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    p = router.GeminiProvider()
    text, _raw = p._one_request_sync(p.model, [router.Message(role="user", content="x")], False, 100)
    assert text == "t"
    assert seen["timeout"] == 60.0                     # v9.9: floor, from their 33
    assert isinstance(seen["context"], ssl.SSLContext)  # certifi store, not bare urllib


# ── 3. honest tool results ──────────────────────────────────────────────────
def test_open_url_retries_once_then_reports_classified_reason(monkeypatch, tmp_path):
    from myagent.tools import executor as ex_mod

    class _TV:
        def __init__(self): self.calls = 0
        def open(self, url):
            self.calls += 1
            if self.calls == 1:
                raise OSError("goto failed: getaddrinfo ENOTFOUND www.example.com")
            return {"tab_id": "t1"}

    class _Launcher:
        def start_uri(self, url): return {"shell_accepted": True}

    ex = ex_mod.Executor.__new__(ex_mod.Executor)   # minimal shell
    ex.tabview = _TV()
    ex.launcher = _Launcher()
    # v13.11: the default is the system browser — the retry path needs managed
    # asked for explicitly (it serves read-page flows, never the default).
    out = ex_mod._open_url(ex, {"url": "https://www.example.com", "managed": True})
    assert out["managed"] is True                    # the retry succeeded
    assert ex.tabview.calls == 2

    class _DeadTV:
        def open(self, url): raise ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED")
    ex2 = ex_mod.Executor.__new__(ex_mod.Executor)
    ex2.tabview = _DeadTV()
    ex2.launcher = _Launcher()
    out2 = ex_mod._open_url(ex2, {"url": "https://www.example.com", "managed": True})
    assert out2["managed"] is False and out2["backend"] == "system"
    assert "SSL certificate check failed" in out2["network_reason"]
    assert "The AURA browser could not start" in out2["fallback_note"]


def test_play_youtube_search_failure_carries_plain_reason(monkeypatch):
    from myagent.tools import media

    class _L:
        def start_uri(self, url): return {"shell_accepted": True}

    class _Researcher:
        def search_web(self, q, max_results=8):
            raise ssl.SSLCertVerificationError("CERTIFICATE_VERIFY_FAILED in frozen runtime")

    m = media.MediaLauncher(researcher=_Researcher(), launcher=_L())
    out = m.play_youtube("রূপসাগর")
    assert out["found_video"] is False
    assert out["error_note"] and "could not be searched" in out["error_note"]
    assert "SSL certificate check failed" in out["error_note"]
    assert out["url"].startswith("https://www.youtube.com/results?search_query=")


def test_doctor_network_check_names_each_host_and_cause(monkeypatch, tmp_path):
    from myagent.tools import doctor

    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    (tmp_path / "provider_config.json").write_text(
        json.dumps({"endpoint": "https://prov.example/v1"}), encoding="utf-8")
    router._CONFIG_CACHE.clear()

    def fake_probe(url, timeout=8.0):
        if "youtube" in url:
            return False, "DNS lookup failed (the site name could not be resolved — internet or DNS problem on this PC)"
        return True, "reachable"

    monkeypatch.setattr(net, "probe", fake_probe)

    class _Ex:  # minimal executor shell
        config = {}
    report = doctor.doctor_report(_Ex(), None)
    net_check = next(c for c in report["checks"] if c["name"] == "network")
    assert net_check["ok"] is False
    assert "duckduckgo" in net_check["detail"] and "ok" in net_check["detail"]
    assert "youtube" in net_check["detail"] and "DNS lookup failed" in net_check["detail"]
    assert "prov.example" in net_check["detail"]   # the user's own endpoint is probed


# ── 4. pipe-storm guard ─────────────────────────────────────────────────────
def test_pipe_busy_detection():
    from myagent.api.server import _is_pipe_busy

    class _Busy(OSError):
        winerror = 231
    assert _is_pipe_busy(_Busy("pipe busy")) is True
    assert _is_pipe_busy(OSError("Access is denied")) is True
    assert _is_pipe_busy(BrokenPipeError("client left")) is False


def test_pipe_worker_exits_instead_of_storming(monkeypatch):
    import myagent.api.server as server_mod

    class _Busy(OSError):
        winerror = 231

    monkeypatch.setattr(server_mod, "_windows_pipe_roundtrip",
                        lambda loop, bridge: (_ for _ in ()).throw(_Busy("busy")))

    exits = {}

    def fake_exit(code):
        exits["code"] = code
        raise SystemExit(code)

    monkeypatch.setattr(server_mod.os, "_exit", fake_exit)
    monkeypatch.setattr(server_mod.threading.Event, "wait", lambda self, t=None: None)

    async def main():
        srv = server_mod._WindowsNamedPipeServer(None)
        srv._run()

    with pytest.raises(SystemExit):
        asyncio.run(main())
    assert exits.get("code") == 0     # the loser runtime exits cleanly, once
