"""The P2 live-smoke harness itself: fail-closed without a key, secret-safe output.

These tests never touch the network: the live path is driven with an injected
client, and the no-key path exits before any provider object exists.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "gemini_smoke.py"

spec = importlib.util.spec_from_file_location("gemini_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

SENTINEL_KEY = "FAKE-KEY-MUST-NEVER-APPEAR-IN-OUTPUT-938475"


def _clean_env() -> dict:
    return {k: v for k, v in os.environ.items()
            if k not in ("GEMINI_API_KEY", "AURA_GEMINI_MODEL")}


def _client_returning(payload: str):
    async def client(messages, *, json_mode=False, max_tokens=1024):
        return payload, {"injected": True}
    return client


def test_no_key_means_no_request_and_exit_2():
    proc = subprocess.run([sys.executable, str(SCRIPT)], cwd=REPO,
                          env=_clean_env(), capture_output=True, text=True, timeout=120)
    assert proc.returncode == smoke.EXIT_NO_KEY, proc.stdout + proc.stderr
    out = json.loads(proc.stdout)
    assert out["result"] == "no-key"
    assert "GEMINI_API_KEY" in out["hint"]
    assert "no request was made" in out["hint"]


def test_pass_summary_is_shape_only_and_never_contains_the_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SENTINEL_KEY)
    good = json.dumps({"steps": [{"verb": "write_file",
                                  "args": {"path": "aura.md", "content": "ok"},
                                  "why": "smoke"}],
                       "blocked": [], "question": None})
    provider = smoke.GeminiProvider(client=_client_returning(good))
    summary = smoke.run_smoke(provider)
    assert summary["result"] == "pass"
    assert summary["provider"] == "gemini"
    assert summary["steps"] == 1
    assert summary["model"] in smoke.GeminiProvider.MODEL_OPTIONS
    assert SENTINEL_KEY not in json.dumps(summary)


def test_malformed_live_plan_fails_the_smoke(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SENTINEL_KEY)
    provider = smoke.GeminiProvider(client=_client_returning("this is not json"))
    with pytest.raises(smoke.SmokeFail):
        smoke.run_smoke(provider)


def test_empty_plan_is_not_a_pass(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SENTINEL_KEY)
    provider = smoke.GeminiProvider(
        client=_client_returning('{"steps": [], "blocked": [], "question": null}'))
    with pytest.raises(smoke.SmokeFail, match="empty plan"):
        smoke.run_smoke(provider)
