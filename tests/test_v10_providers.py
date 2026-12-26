"""v10.0 — three reasoning APIs in the runtime chain: Gemini, Groq, OpenRouter.

Field request (2026-12-23, with four screenshots of the reference app):
"akhon ami cacci 3 ta api use korte Gemini, Groq, and open router" — and the
useful config work was delegated to the agent ("baki je je kaj ba configer
korte hobe eta tumi neje kore nebe jeta amr jonno usefull hobe").

Pinned here:
1. OpenAiCompatProvider now takes explicit (name, endpoint, model, env_key) so
   one class serves every OpenAI-compatible reasoning API — while the
   no-argument constructor keeps the exact v9.8/v9.9 behaviour (nemotron slot).
2. build_providers() falls back across nemotron → groq → openrouter → gemini →
   (v13.25.11: the xAI grok native was removed — Gemini is the only native).
3. provider_config.json carries the groq/openrouter sections the settings page
   now writes.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from myagent import net
from myagent.providers import router


def _aura_home(monkeypatch, tmp_path, cfg: dict | None):
    home = tmp_path / ".aura"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("AURA_HOME", str(home))
    cfg_file = home / "provider_config.json"
    if cfg is not None:
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
    elif cfg_file.exists():
        cfg_file.unlink()
    router._CONFIG_CACHE.clear()
    return home


# ── 1. explicit parameters: one class, three APIs ─────────────────────────────
def test_openai_compat_provider_accepts_explicit_params(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, None)               # config file absent on purpose
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    p = router.OpenAiCompatProvider(name="groq-compat",
                                    endpoint="https://api.groq.com/openai/v1/",
                                    model="llama-3.3-70b-versatile",
                                    env_key="GROQ_API_KEY")
    assert p.name == "groq-compat"
    assert p.endpoint == "https://api.groq.com/openai/v1"   # trailing slash stripped
    assert p.model == "llama-3.3-70b-versatile"
    assert p.api_key == "gsk_x"
    assert p.configured() is True


def test_openai_compat_provider_strips_models_prefix_for_explicit_model(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-x")
    p = router.OpenAiCompatProvider(name="openrouter-compat",
                                    endpoint="https://openrouter.ai/api/v1",
                                    model="models/thing:free",
                                    env_key="OPENROUTER_API_KEY")
    assert p.model == "thing:free"                        # same strip as v9.9


def test_no_argument_constructor_keeps_v9_behaviour(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {"endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
                                       "modelId": "models/gemini-3.5-flash-lite"})
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    p = router.OpenAiCompatProvider()
    assert p.name == "openai-compat"
    assert p.model == "gemini-3.5-flash-lite"
    assert p.api_key == "secret"                          # GEMINI_API_KEY, unchanged
    assert p.configured() is True


def test_explicit_env_key_never_falls_back_to_gemini_key(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, None)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    p = router.OpenAiCompatProvider(name="groq-compat", endpoint="https://api.groq.com/openai/v1",
                                    model="m", env_key="GROQ_API_KEY")
    assert p.api_key is None                              # no accidental cross-use
    assert p.configured() is False


# ── 2. the fallback chain ─────────────────────────────────────────────────────
def test_build_providers_chains_three_user_apis_then_natives(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {
        "endpoint": "https://generativelanguage.googleapis.com/v1beta/openai",
        "modelId": "models/gemini-3.5-flash-lite",
        "groq": {"endpoint": "https://api.groq.com/openai/v1", "modelId": "llama-3.3-70b-versatile"},
        "openrouter": {"endpoint": "https://openrouter.ai/api/v1", "modelId": "meta-llama-3.3-70b:free"},
    })
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-key")
    names = [p.name for p in router.build_providers()]
    # v13.25.11: xAI Grok removed (Gemini primary + Groq fallback architecture)
    assert names == ["openai-compat", "groq-compat", "openrouter-compat", "gemini"]


def test_each_candidate_needs_endpoint_model_and_key(monkeypatch, tmp_path):
    # sections present but keys missing → the natives only
    _aura_home(monkeypatch, tmp_path, {
        "groq": {"endpoint": "https://api.groq.com/openai/v1", "modelId": "m"},
        "openrouter": {"endpoint": "https://openrouter.ai/api/v1", "modelId": "m"},
    })
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    names = [p.name for p in router.build_providers()]
    assert names == ["gemini"]

    # keys present but model empty → still excluded (nothing is guessed)
    _aura_home(monkeypatch, tmp_path, {
        "groq": {"endpoint": "https://api.groq.com/openai/v1", "modelId": ""},
    })
    monkeypatch.setenv("GROQ_API_KEY", "gsk-key")
    names = [p.name for p in router.build_providers()]
    assert "groq-compat" not in names


def test_groq_compat_calls_the_groq_endpoint_with_bearer(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, {
        "groq": {"endpoint": "https://api.groq.com/openai/v1", "modelId": "llama-3.3-70b-versatile"},
    })
    monkeypatch.setenv("GROQ_API_KEY", "gsk-key")
    p = [p for p in router.build_providers() if p.name == "groq-compat"][0]
    seen = {}

    def fake_post(url, headers, payload, timeout):
        seen.update(url=url, headers=headers, payload=payload)
        return {"choices": [{"message": {"content": "দ্রুত উত্তর"}}]}

    monkeypatch.setattr(net, "https_post_json", fake_post)
    out = asyncio.run(p.complete([router.Message(role="user", content="hi")]))
    assert out.text == "দ্রুত উত্তর"
    assert out.provider == "groq-compat"
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer gsk-key"
    assert seen["payload"]["model"] == "llama-3.3-70b-versatile"


def test_nothing_configured_is_still_the_old_chain(monkeypatch, tmp_path):
    _aura_home(monkeypatch, tmp_path, None)
    for var in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "AURA_PROVIDER_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert [p.name for p in router.build_providers()] == ["gemini"]
