"""v13.5 — "agent still cannot read the screen — check it" (field report 2026-12-24).

The whole screen-read path was traced end to end and one real defect explained
the user's experience completely:

* ``GeminiProvider.describe_image`` pinned ``self.model`` — DEFAULT_MODEL
  "gemini-3.8-flash" — with NO configured-model chain. The code's OWN comments
  (v9.9) document that this user's key has access to their configured Model ID
  (gemini-3.5-flash-lite) and NOT necessarily to the default. So on their
  machine every ``explain_screenshot``/``screen_click`` vision call died on a
  Google 404 and the router answered "no provider could describe the image" —
  the agent literally could not read the screen, no matter the settings.

Fixed here:
1. Gemini vision now walks the SAME verified-model chain as the text path
   (the user's configured Model ID leads; a 404 walks the catalog).
2. OpenAiCompatProvider (the user's own working default — Gemini on its
   OpenAI-compatible endpoint, multimodal gemini-3.5-flash-lite) gained
   ``describe_image`` with standard OpenAI image parts; a text-only model
   refuses with an honest "cannot see images (HTTP 400)".
3. Router.describe_image names the REAL per-provider reason (our own error
   text only — raw exception messages stay sanitised, test_v74's pin) and the
   final message says exactly what to change in Settings → Providers.
4. The doctor gained a ``vision`` check: a genuine 1×1-PNG live probe through
   the exact call the screen verbs use, so the diagnosis itself now says
   whether screen reading can work — and why not when it cannot.
5. Local intents route the plain phrasings people type ("স্ক্রিনটা পড়ো",
   "screen read koro") to explain_screenshot; the planner preamble forbids
   "I cannot see the screen" without planning the tool first; the no-provider
   failure message names the product's Settings page, not environment variables.
"""
import io
import json
import pathlib
import sys
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

import pytest  # noqa: E402

import myagent.net as net  # noqa: E402
from myagent.errors import ConfigMissing, ProviderUnavailable  # noqa: E402
from myagent.providers import router as router_mod  # noqa: E402
from myagent.providers.router import (GeminiProvider, OpenAiCompatProvider,  # noqa: E402
                                      Router, SECURITY_PREAMBLE)

GEMINI_OK = {"candidates": [{"content": {"parts": [{"text": "একটা ডেস্কটপ দেখা যাচ্ছে"}]}}]}
PNG = b"\x89PNG\r\n\x1a\nfake-small-png"


def _fake_urlopen(responses):
    """urlopen_ctx double: per-call (status_code, payload) list + url log."""
    calls = []

    def fake(req, timeout):
        calls.append(req.full_url)
        code, payload = responses[min(len(calls) - 1, len(responses) - 1)]
        if code != 200:
            raise urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(b""))
        raw = json.dumps(payload).encode()

        class Ctx:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, _n=None):
                return raw

        return Ctx()

    return fake, calls


def _with_config(monkeypatch, tmp_path, model_id):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    (tmp_path / "provider_config.json").write_text(
        json.dumps({"modelId": model_id}), encoding="utf-8")
    router_mod._CONFIG_CACHE.clear()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")


# ── 1. Gemini vision walks the verified-model chain ──────────────────────────

def test_gemini_vision_uses_the_users_configured_model_first(monkeypatch, tmp_path):
    """The actual bug: vision pinned the default model the user's key may not
    have. Their configured Model ID (settings screenshot) must lead the chain."""
    _with_config(monkeypatch, tmp_path, "models/gemini-3.5-flash-lite")
    fake, calls = _fake_urlopen([(200, GEMINI_OK)])
    monkeypatch.setattr(net, "urlopen_ctx", fake)
    prov = GeminiProvider()
    out = prov.describe_image(PNG, "describe")
    assert "ডেস্কটপ" in out
    assert "gemini-3.5-flash-lite:generateContent" in calls[0]


def test_gemini_vision_404_walks_the_catalog_chain(monkeypatch, tmp_path):
    _with_config(monkeypatch, tmp_path, "models/gemini-3.5-flash-lite")
    fake, calls = _fake_urlopen([(404, None), (404, None), (200, GEMINI_OK)])
    monkeypatch.setattr(net, "urlopen_ctx", fake)
    prov = GeminiProvider()
    out = prov.describe_image(PNG, "describe")
    assert "ডেস্কটপ" in out
    assert len(calls) == 3                      # configured → default → catalog
    assert "gemini-3.5-flash-lite" in calls[0]
    assert "gemini-3.8-flash" in calls[1]      # DEFAULT_MODEL comes second


def test_gemini_vision_all_models_gone_names_the_reason(monkeypatch, tmp_path):
    _with_config(monkeypatch, tmp_path, "models/gemini-3.5-flash-lite")
    fake, _calls = _fake_urlopen([(404, None)])
    monkeypatch.setattr(net, "urlopen_ctx", fake)
    prov = GeminiProvider()
    with pytest.raises(ProviderUnavailable) as exc:
        prov.describe_image(PNG, "describe")
    assert "not available for this key (HTTP 404)" in str(exc.value)


# ── 2. the user's own working OpenAI-compatible slot can see images ─────────

def _compat(monkeypatch, post):
    monkeypatch.setattr(net, "https_post_json", post)
    return OpenAiCompatProvider(api_key="k" * 12, endpoint="https://x.example/v1",
                                model="gemini-3.5-flash-lite")


def test_compat_provider_describes_with_openai_image_parts(monkeypatch):
    seen = {}

    def fake_post(url, headers, body, timeout):
        seen["url"] = url
        seen["body"] = body
        return {"choices": [{"message": {"content": "স্ক্রিনে একটা গান চলছে"}}]}

    prov = _compat(monkeypatch, fake_post)
    out = prov.describe_image(PNG, "what is this")
    assert "গান" in out
    parts = seen["body"]["messages"][0]["content"]
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert seen["body"]["model"] == "gemini-3.5-flash-lite"
    assert seen["url"] == "https://x.example/v1/chat/completions"


def test_compat_text_only_model_refuses_honestly(monkeypatch):
    def fake_post(url, headers, body, timeout):
        raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b""))

    prov = _compat(monkeypatch, fake_post)
    with pytest.raises(ProviderUnavailable) as exc:
        prov.describe_image(PNG, "p")
    assert "cannot see images (HTTP 400)" in str(exc.value)
    assert "openai-compat" in str(exc.value)


def test_compat_vision_needs_configuration():
    prov = OpenAiCompatProvider(api_key=None, endpoint="", model="")
    with pytest.raises(ConfigMissing):
        prov.describe_image(PNG, "p")


def test_every_configured_slot_now_claims_vision():
    """compat + gemini + grok all carry describe_image — 'no vision' only
    remains for providers that are genuinely not configured."""
    for cls in (OpenAiCompatProvider, GeminiProvider):
        assert callable(getattr(cls, "describe_image", None)), cls.__name__


# ── 3+4. router honesty: real reasons, sanitised raw errors, actionable end ──

class _Prov:
    def __init__(self, name, reply=None, exc=None):
        self.name = name
        self._reply, self._exc = reply, exc

    def configured(self):
        return True

    def describe_image(self, png, prompt):
        if self._exc is not None:
            raise self._exc
        return self._reply


def test_router_walks_past_a_vision_refusal_and_answers():
    bad = _Prov("groq-compat", exc=ProviderUnavailable(
        "groq-compat: the configured model cannot see images (HTTP 400)"))
    good = _Prov("nemotron", reply="ডেস্কটপ")
    assert Router([bad, good]).describe_image(PNG, "p") == "ডেস্কটপ"


def test_router_names_real_reasons_and_the_settings_fix():
    from myagent.providers.router import _vision_cooldown
    _vision_cooldown.clear()   # v13.26.47 breaker is session state; isolate
    bad = _Prov("groq-compat", exc=ProviderUnavailable(
        "groq-compat: the configured model cannot see images (HTTP 400)"))
    with pytest.raises(ProviderUnavailable) as exc:
        Router([bad]).describe_image(PNG, "p")
    msg = str(exc.value)
    assert "cannot see images (HTTP 400)" in msg     # OUR error text is named
    assert "Settings → Providers" in msg             # actionable, not a dead end
    assert "gemini-3.5-flash-lite" in msg


def test_router_never_echoes_raw_exception_text():
    boom = _Prov("boom", exc=RuntimeError("secret token xyz"))
    with pytest.raises(ProviderUnavailable) as exc:
        Router([boom]).describe_image(PNG, "p")
    assert "boom" in str(exc.value)
    assert "secret" not in str(exc.value)            # sanitised contract (test_v74 pin)


# ── 5. local intents: the plain phrasings route deterministically ───────────

def test_plain_screen_read_phrasings_plan_explain_screenshot():
    from myagent.orchestration.local_intents import local_plan
    for text in ["স্ক্রিনটা পড়ো", "স্ক্রিনে কী আছে", "স্ক্রিন দেখে বলো কি হচ্ছে",
                 "screen read koro", "screen poro", "স্ক্রিনশটের ব্যাখ্যা দাও"]:
        plan = local_plan(text)
        assert plan is not None and plan.steps[0].verb == "explain_screenshot", text


def test_screen_text_questions_stay_on_the_instant_ocr_path():
    from myagent.orchestration.local_intents import local_plan
    plan = local_plan("স্ক্রিনে কী লেখা আছে?")
    assert plan is not None and plan.steps[0].verb == "take_screenshot"


def test_unrelated_read_phrases_do_not_become_screen_commands():
    from myagent.orchestration.local_intents import local_plan
    for text in ["বইটা পড়ো", "খবর পড়ে শোনাও"]:
        plan = local_plan(text)
        assert plan is None or plan.steps[0].verb != "explain_screenshot", text


def test_screenshot_show_request_stays_with_the_model():
    """Pinned product decision (test_local_intents): 'স্ক্রিনশট দেখাও' is the
    model's — v13.5's broadened hints must not steal it."""
    from myagent.orchestration.local_intents import local_plan
    assert local_plan("স্ক্রিনশট দেখাও") is None


# ── 6. the doctor can now SEE whether screen reading works ──────────────────

def _doctor(monkeypatch, tmp_path, router):
    from myagent.tools.doctor import doctor_report
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setattr(net, "probe", lambda url, timeout=8.0: (True, "reachable"))

    class Ex:
        screen = None
        system = None
        radio = None
        config = {}

    return doctor_report(Ex(), router)


def test_doctor_vision_probe_ok(monkeypatch, tmp_path):
    seen = {}

    class R:
        def describe_image(self, png, prompt):
            seen["png"] = png
            seen["prompt"] = prompt
            return "ok"

    report = _doctor(monkeypatch, tmp_path, R())
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["vision"]["ok"] is True
    assert "vision live probe ok" in by_name["vision"]["detail"]
    assert seen["png"].startswith(b"\x89PNG")      # a real tiny PNG, not a stub
    assert "vision" not in report["problems"]


def test_doctor_vision_probe_names_the_real_failure(monkeypatch, tmp_path):
    class R:
        def describe_image(self, png, prompt):
            raise ProviderUnavailable(
                "no provider could describe the image — gemini: gemini model "
                "gemini-3.8-flash is not available for this key (HTTP 404)")

    report = _doctor(monkeypatch, tmp_path, R())
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["vision"]["ok"] is False
    assert "HTTP 404" in by_name["vision"]["detail"]
    assert "vision" in report["problems"]


def test_doctor_vision_without_a_provider_says_so(monkeypatch, tmp_path):
    report = _doctor(monkeypatch, tmp_path, None)
    by_name = {c["name"]: c for c in report["checks"]}
    assert by_name["vision"]["ok"] is False
    assert "no AI provider configured" in by_name["vision"]["detail"]


# ── 7. prompt + product-grade failure text pins ─────────────────────────────

def test_planner_preamble_forbids_cannot_see_the_screen():
    assert "explain_screenshot" in SECURITY_PREAMBLE
    assert "Never say you cannot see the screen without" in SECURITY_PREAMBLE


def test_explain_without_provider_names_the_settings_page(tmp_path, monkeypatch):
    from myagent.tools.executor import TOOLS, Executor
    from myagent.tools.screen import ScreenCapture
    monkeypatch.setenv("AURA_HOME", str(tmp_path))

    class FakeFrames:
        def grab(self):
            return b"\xff\xff\xff" * 4, 2, 2

    class _EmptyOcr:
        def read(self, png):
            return ""

    # v13.26.8: no provider now falls back to local OCR; the honest,
    # Settings-naming failure is for "vision dead AND OCR empty" — pinned
    # hermetically (empty stub OCR + no foreground title to borrow).
    ex = Executor(screen=ScreenCapture(backend=FakeFrames(), home=tmp_path),
                  ocr=_EmptyOcr())
    monkeypatch.setattr("myagent.perception.events.windows_foreground",
                        lambda: None)
    from myagent.errors import ToolFailed
    with pytest.raises(ToolFailed) as exc:
        TOOLS["explain_screenshot"](ex, {})
    assert "Settings → Providers" in str(exc.value)
