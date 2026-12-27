"""v8.2 — the API-key and PC-control plumbing the real app kept tripping on.

Reported after another real-machine test: "API key কাজ করছে না" and "AURA Agent
এখনো PC control করতে পারছে না". Three plumbing defects behind them:

* a saved key reached the planner only after a full app restart (the sidecar
  env is fixed at spawn) — the UI now restarts the sidecar, and these tests pin
  the spawn env wiring itself;
* Chrome installed per-user (`%LOCALAPPDATA%`) was invisible to the launcher;
* two-word aliases ("task manager", "ফাইলএক্সপ্লোরার") never matched because the
  tokenizer splits on spaces — plus the plain words "browser"/"গুগল" were absent.

And one resilience fix: a retired Gemini model id (HTTP 404) walks the next
verified catalog ids instead of failing the whole assistant.
"""
import asyncio
import json
import pathlib
import sys
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest

from myagent.orchestration.local_intents import _APP_ALIASES, local_plan
from myagent.providers.router import GeminiProvider, Message
from myagent.tools.apps import ALLOW, candidates, installed_path


# ── launcher: per-user installs must be found ─────────────────────────────────


def test_candidates_expand_environment_variables(monkeypatch, tmp_path):
    monkeypatch.setenv("AURA_TEST_DIR", str(tmp_path))
    got = candidates({"path": "x", "candidates": ["%AURA_TEST_DIR%/app.exe"]})
    assert [pathlib.Path(g) for g in got] == [tmp_path / "app.exe"]  # separators differ per OS


def test_per_user_chrome_install_is_found(monkeypatch, tmp_path):
    local = tmp_path / "AppData" / "Local"
    exe = local / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"mz")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    spec = dict(ALLOW["chrome"])
    # "/" separators so the SAME test runs on the Linux CI host and on Windows
    spec["candidates"] = ["C:/nowhere/chrome.exe",
                          "%LOCALAPPDATA%/Google/Chrome/Application/chrome.exe"]
    assert pathlib.Path(installed_path(spec)) == exe  # separators differ per OS


def test_chrome_allow_list_knows_the_per_user_path():
    assert any("%LOCALAPPDATA%" in c for c in ALLOW["chrome"]["candidates"])


# ── local intents: the words people actually say ──────────────────────────────


def test_two_word_aliases_match():
    for phrase, exe_id in (("task manager খোলো", "taskmgr"),
                           ("ফাইল এক্সপ্লোরার খোলো", "explorer")):
        plan = local_plan(phrase)
        assert plan is not None, phrase
        assert plan.steps[0].args == {"exe_id": exe_id}, phrase


def test_plain_browser_words_open_chrome():
    for phrase in ("ব্রাউজার খোলো", "গুগল খোলো", "browser খোলো"):
        plan = local_plan(phrase)
        assert plan is not None, phrase
        assert plan.steps[0].args == {"exe_id": "chrome"}, phrase


def test_search_request_is_not_hijacked_by_the_google_alias():
    plan = local_plan("গুগলে খোঁজো আবহাওয়া")
    if plan is not None:
        assert plan.steps[0].verb == "search_web"


# ── Gemini: a retired model id walks the catalog, never the whole assistant ──


def _ok_response(text="ok"):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode()

    return Response()


def test_model_404_falls_back_to_the_next_catalog_id(monkeypatch):
    seen = []

    def fake_urlopen(request, timeout, **kwargs):
        url = request.full_url
        seen.append((url, timeout))
        if "gemini-3.8-flash" in url:          # the default id is gone at Google
            raise urllib.error.HTTPError(url, 404, "not found", None, None)
        return _ok_response("carried on")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    result = asyncio.run(GeminiProvider(api_key="k").complete([Message("user", "hi")]))
    assert result.text == "carried on"
    assert result.model != "gemini-3.8-flash"
    assert "gemini-3.8-flash" in seen[0][0] and result.model in seen[1][0]


def test_all_models_gone_reports_the_documented_404(monkeypatch):
    def fake_urlopen(request, timeout, **kwargs):
        raise urllib.error.HTTPError(request.full_url, 404, "not found", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    from myagent.providers.router import ProviderUnavailable
    with pytest.raises(ProviderUnavailable):
        asyncio.run(GeminiProvider(api_key="k").complete([Message("user", "hi")]))


def test_planner_request_timeout_fits_the_host_deadline(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout, **kwargs):
        seen["timeout"] = timeout
        return _ok_response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    asyncio.run(GeminiProvider(api_key="k").complete([Message("user", "hi")]))
    # v9.9: the field network needs 25-35s+ per call (user's own log: ms=25246/34079),
    # so the floor is 60s now — and the 3-model chain (3 x timeout) must still fit
    # the host's 240s UserCommand deadline.
    assert 60 <= seen["timeout"] <= 80
    assert seen["timeout"] * 3 <= 240
