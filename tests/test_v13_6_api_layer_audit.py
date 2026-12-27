"""v13.6 — deep API-layer audit ("API-te kono somossa ache kina, deeply analyze koro").

The user asked for a full inspection of the provider/API layer: what each API
does, how it works, whether it can work properly, and whether connectivity has
problems. The audit verified the key flow end to end (Settings → OS keyring →
sidecar env → runtime providers — consistent on both sides, no mismatch) and
found four real defects, each pinned here:

1. **A slow provider froze the whole runtime.** OpenAiCompatProvider.complete
   ran its synchronous network call directly inside the async function — on a
   slow network (2×120 s retry) it blocked the single event loop the pipe
   dispatches on, so HealthProbe, TaskList and even CancelTask (the STOP
   button) could not get through. Now to_thread keeps the pipe answering.
2. **No shared time budget on a chat completion.** The retry loop alone could
   take 2×120 s — exactly the host's 240 s UserCommand deadline — so a slow
   network still ended in E_TIMEOUT. One 200 s budget now covers the WHOLE
   chain walk; every request is capped by what remains, and exhaustion is an
   honest named error BEFORE the host's deadline.
3. **A pasted OpenRouter key without a picked model silently sat out the
   chain.** The safe, always-valid "openrouter/auto" id now fills that gap
   (Groq deliberately gets NO guessed default — its model ids retire without
   notice).
4. **The diagnosis could not see the user's own APIs.** The doctor's network
   check probed Google/DuckDuckGo/YouTube but never api.groq.com or
   openrouter.ai. Both are now probed and named; a 401 on a models endpoint
   reads as "reachable", because the server answered.

Plus one dead knob wired up: Settings → Providers "Research max results" was
written to provider_config.json and never read; it now drives the search
verbs' default (an explicit argument still wins).
"""
import asyncio
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest  # noqa: E402

import myagent.net as net  # noqa: E402
from myagent.errors import ProviderUnavailable  # noqa: E402
from myagent.providers import router as router_mod  # noqa: E402
from myagent.providers.router import (Completion, Message, OpenAiCompatProvider,  # noqa: E402
                                      Router, build_providers)

MSG = [Message("user", "hi")]


def _compat():
    return OpenAiCompatProvider(api_key="k" * 12, endpoint="https://x.example/v1",
                                model="gemini-3.5-flash-lite")


# ── 1. a slow provider must not freeze the pipe ──────────────────────────────

def test_compat_complete_keeps_the_event_loop_alive():
    prov = _compat()

    def slow_sync(_messages, _json_mode, _max_tokens):
        time.sleep(0.4)                       # a blocking network call
        return "ok-text", {}

    prov._one_request_sync = slow_sync

    async def main():
        ticks = []

        async def ticker():
            for _ in range(4):
                await asyncio.sleep(0.05)
                ticks.append(1)

        done = asyncio.create_task(prov.complete(MSG))
        t = asyncio.create_task(ticker())
        comp = await done
        await t
        return comp, len(ticks)

    comp, n = asyncio.run(main())
    assert comp.text == "ok-text"
    assert n == 4, "the ticker must run WHILE the provider is thinking (was frozen)"


# ── 2. one shared budget per completion ──────────────────────────────────────

def test_complete_remaining_caps_and_then_refuses(monkeypatch):
    prov = _compat()
    seen = {}

    def fake_post(url, headers, body, timeout):
        seen["timeout"] = timeout
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(net, "https_post_json", fake_post)
    router_mod._complete_deadline = time.monotonic() + 5.0
    try:
        prov._one_request_sync(MSG, False, 16)
        # <= deadline budget, modulo float dust: deadline-now at large
        # monotonic magnitudes can round to 5.000000000000057 (Windows CI).
        assert seen["timeout"] <= 5.0 + 1e-6
        router_mod._complete_deadline = time.monotonic() - 1.0
        with pytest.raises(ProviderUnavailable) as exc:
            prov._one_request_sync(MSG, False, 16)
        assert "time budget" in str(exc.value)
    finally:
        router_mod._complete_deadline = None


def test_router_complete_opens_and_closes_the_budget():
    seen = {}

    class P:
        name = "p"

        def configured(self):
            return True

        async def complete(self, messages, *, json_mode=False, max_tokens=1024):
            seen["deadline_during"] = router_mod._complete_deadline
            return Completion(text="ok", provider="p", model="m", ms=1, raw={})

    out = asyncio.run(Router([P()]).complete(MSG))
    assert out.text == "ok"
    assert seen["deadline_during"] is not None
    assert router_mod._complete_deadline is None      # never leaks past the call


# ── 3. an OpenRouter key without a picked model still works ─────────────────

def test_openrouter_key_without_model_joins_as_auto(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k" * 30)
    monkeypatch.setenv("GROQ_API_KEY", "g" * 30)
    (tmp_path / "provider_config.json").write_text(json.dumps({
        "openrouter": {"endpoint": "https://openrouter.ai/api/v1", "modelId": ""},
        "groq": {"endpoint": "https://api.groq.com/openai/v1", "modelId": ""},
    }), encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()
    chain = build_providers()
    names = {p.name: p for p in chain}
    assert "openrouter-compat" in names
    assert names["openrouter-compat"].model == "openrouter/auto"
    # Groq gets no guessed default: an empty model id keeps it OUT of the chain
    assert "groq-compat" not in names


def test_openrouter_picked_model_still_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k" * 30)
    (tmp_path / "provider_config.json").write_text(json.dumps({
        "openrouter": {"endpoint": "https://openrouter.ai/api/v1",
                       "modelId": "openai/gpt-oss-20b:free"},
    }), encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()
    chain = build_providers()
    assert any(p.name == "openrouter-compat" and p.model == "openai/gpt-oss-20b:free"
               for p in chain)


# ── 4. the diagnosis now probes the user's own APIs ─────────────────────────

def test_doctor_network_probes_groq_and_openrouter(monkeypatch, tmp_path):
    from myagent.tools.doctor import doctor_report
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    (tmp_path / "provider_config.json").write_text("{}", encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()
    probed = {}

    def fake_probe(url, timeout=8.0):
        probed[url] = True
        if "groq" in url:
            return False, "the site answered with an HTTP error (401)"
        return True, "reachable"

    monkeypatch.setattr(net, "probe", fake_probe)

    class Ex:
        screen = None
        system = None
        radio = None
        config = {}

    report = doctor_report(Ex(), None)
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "network")
    assert any("api.groq.com" in u for u in probed), "Groq must be probed"
    assert any("openrouter.ai" in u for u in probed), "OpenRouter must be probed"
    assert "groq(api.groq.com): reachable — the server answered (no key sent)" in detail


# ── 5. the Research max-results knob is alive ───────────────────────────────

def _default_max(monkeypatch, tmp_path, config):
    from myagent.tools.executor import _research_default_max_results
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    if config is not None:
        (tmp_path / "provider_config.json").write_text(json.dumps(config), encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()
    return _research_default_max_results()


def test_research_knob_drives_the_default(monkeypatch, tmp_path):
    assert _default_max(monkeypatch, tmp_path, {"research": {"maxResults": 5}}) == 5
    assert _default_max(monkeypatch, tmp_path, {"research": {"maxResults": "junk"}}) == 8
    assert _default_max(monkeypatch, tmp_path, {}) == 8
    assert _default_max(monkeypatch, tmp_path, {"research": {"maxResults": 99}}) == 20  # clamped


def test_explicit_max_results_still_wins(monkeypatch, tmp_path):
    from myagent.tools.executor import TOOLS, Executor
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    (tmp_path / "provider_config.json").write_text(json.dumps({"research": {"maxResults": 5}}),
                                                   encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()

    class FakeResearcher:
        def __init__(self):
            self.calls = []

        def search_web(self, query, *, max_results=8):
            self.calls.append(max_results)
            return {"results": []}

    r = FakeResearcher()
    ex = Executor(research=r)
    TOOLS["search_web"](ex, {"query": "x", "max_results": 3})
    TOOLS["search_web"](ex, {"query": "x"})
    assert r.calls == [3, 5]
