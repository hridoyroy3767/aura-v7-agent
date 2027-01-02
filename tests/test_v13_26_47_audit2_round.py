"""v13.26.47 audit round 2 (user audit 2027-01-02, issues V-02/AI-01/M-03/W-01/MEM-01):
- AI-01: Router.complete shares the vision cooldown breaker — a provider
  that just 429'd is SKIPPED on the next text call, not re-burned.
- V-02: when cloud vision is dead, locate() falls through to literal OCR
  word boxes (no provider involved) instead of dying with the chain.
- W-01: window verbs carry top-level `stages` + `stage_status` — launched /
  detected / restored / foregrounded / verified are never collapsed.
- M-03: search relevance — generic tokens ("today") alone never qualify a
  junk row ("today's weather" must not be won by CalendarDate/Today Show).
- MEM-01: extraction backoff cap is 300s (was 600s).
- Catalog: Brave Search (keyed, bot-wall-free) is offered with its
  $secret: reference prefilled (the HP-proven DDG-VQD workaround path).
"""
import asyncio
from types import SimpleNamespace

import pytest

from myagent.errors import ProviderRateLimited
from myagent.providers.router import Completion, Router, _vision_cooldown
from myagent.research.providers import _rows_plausible
from myagent.tools.vision_control import VisionControl
from myagent.tools.window_manager import window_stage_status


@pytest.fixture(autouse=True)
def _clean_cooldown():
    _vision_cooldown.clear()
    yield
    _vision_cooldown.clear()


# ── AI-01: text chain cooldown ──────────────────────────────────────────────

class _FakeProvider:
    def __init__(self, name, *, fail=False):
        self.name = name
        self.fail = fail
        self.calls = 0

    def configured(self):
        return True

    async def complete(self, messages, *, json_mode=False, max_tokens=1024):
        self.calls += 1
        if self.fail:
            raise ProviderRateLimited("slow down")
        return Completion(text="ok", provider=self.name, model="m", ms=1)


def _run(coro):
    return asyncio.run(coro)


def test_text_chain_cools_down_a_429_provider():
    dead = _FakeProvider("dead", fail=True)
    good = _FakeProvider("good")
    router = Router(providers=[dead, good], retry_delay_s=0.0)
    msgs = [SimpleNamespace(role="user", content="hi")]
    c1 = _run(router.complete(msgs))
    assert c1.provider == "good"
    assert dead.calls == 2                 # initial try + 1 retry, then sidelined
    assert "dead" in _vision_cooldown
    c2 = _run(router.complete(msgs))
    assert c2.provider == "good"
    assert dead.calls == 2                 # skipped instantly on the next call
    assert c2.fallback_used is False       # good was FIRST tried, not a fallback


def test_text_chain_success_clears_cooldown():
    flaky = _FakeProvider("flaky", fail=True)
    router = Router(providers=[flaky], retry_delay_s=0.0)
    with pytest.raises(Exception):
        _run(router.complete([SimpleNamespace(role="user", content="hi")]))
    assert "flaky" in _vision_cooldown
    flaky.fail = False
    _vision_cooldown["flaky"] = 0.0        # cooldown window passed
    c = _run(router.complete([SimpleNamespace(role="user", content="hi")]))
    assert c.provider == "flaky"
    assert "flaky" not in _vision_cooldown  # success cleared the breaker


# ── V-02: OCR-box locate rung ───────────────────────────────────────────────

class _FakeFrames:
    W, H = 100, 60

    def grab_rgb(self):
        return b"\x10" * (self.W * self.H * 3), self.W, self.H


class _FakeOcr:
    def __init__(self, boxes):
        self.boxes = boxes

    def read_boxes(self, png):
        return list(self.boxes)


def _vision_dead(png, prompt):
    raise ProviderRateLimited("no credits")


def test_locate_falls_through_to_ocr_when_vision_dead():
    vc = VisionControl(
        frames=_FakeFrames(), vision=_vision_dead,
        ocr=_FakeOcr([{"text": "Cancel", "x": 2, "y": 2, "w": 10, "h": 5},
                      {"text": "Save", "x": 40, "y": 20, "w": 20, "h": 10}]))
    hit = vc.locate("Save")
    assert hit["found"] is True
    assert hit["method"] == "ocr-text"
    assert (hit["x"], hit["y"]) == (50, 25)          # box centre
    assert any(str(a).startswith("vision:unavailable") for a in hit["attempts"])


def test_locate_ocr_prefers_exact_word_and_stays_honest_on_miss():
    vc = VisionControl(
        frames=_FakeFrames(), vision=_vision_dead,
        ocr=_FakeOcr([{"text": "Save-as", "x": 0, "y": 0, "w": 30, "h": 8},
                      {"text": "save", "x": 60, "y": 40, "w": 16, "h": 8}]))
    hit = vc.locate("Save")
    assert hit["found"] is True and (hit["x"], hit["y"]) == (68, 44)
    miss = vc.locate("Teleport")
    assert miss["found"] is False
    assert "ocr:not-found" in miss["attempts"]


def test_locate_without_ocr_backend_still_fails_honestly():
    vc = VisionControl(frames=_FakeFrames(), vision=_vision_dead)
    miss = vc.locate("Save")
    assert miss["found"] is False
    assert "ocr:no-boxes" in miss["attempts"]


# ── W-01: staged window status ──────────────────────────────────────────────

def test_window_stage_status_ladder():
    assert window_stage_status(None)[0] == "unverified"
    base = {"window_found": False, "window_visible": False,
            "window_restored": False, "foreground": False, "success": False}
    assert window_stage_status(base)[0] == "launched-not-detected"
    assert window_stage_status({**base, "window_found": True})[0] == "detected-not-visible"
    assert window_stage_status({**base, "window_found": True,
                                "window_visible": True})[0] == "visible-not-restored"
    assert window_stage_status({**base, "window_found": True, "window_visible": True,
                                "window_restored": True})[0] == "restored-not-foregrounded"
    full = {**base, "window_found": True, "window_visible": True,
            "window_restored": True, "foreground": True, "success": True}
    status, stages = window_stage_status(full)
    assert status == "foreground-verified"
    assert all(stages.values())


class _StagedLauncher:
    """FakeLauncher contract (test_v13_13 shape) with full stage keys."""

    def __init__(self, *, foreground):
        self.foreground = foreground

    def launch(self, exe_id, spec):
        return {"exe_id": exe_id, "pid": 4242, "path": spec["path"],
                "window_title": "Notepad", "launched": True,
                "activation": {
                    "success": self.foreground, "foreground": self.foreground,
                    "window_found": True, "window_visible": True,
                    "window_restored": True,
                    "activated_title": "Notepad",
                    "error": None if self.foreground else "foreground-lock",
                    "note": ("brought to the foreground" if self.foreground
                             else "the window was opened, but Windows did not "
                                  "allow bringing it to the foreground")}}

    def start_uri(self, uri):
        return self.launch("x", {"path": "x"})

    def open_folder(self, path):
        return self.launch("x", {"path": path})


def _executor_with(tmp_path, launcher):
    from myagent.policy.policy import PolicyEngine
    from myagent.tools.executor import Executor
    eng = PolicyEngine(allow_roots=(tmp_path.resolve(),))
    return Executor(engine=eng, trash_dir=tmp_path / "trash", launcher=launcher)


def test_open_app_reports_stages_not_a_collapsed_success(tmp_path):
    ev = _executor_with(tmp_path, _StagedLauncher(foreground=False)).execute(
        "open_app", {"exe_id": "notepad"})
    assert ev.ok is True                       # the launch DID happen
    assert ev.verified is False                # ...foreground did NOT
    assert ev.data["stage_status"] == "restored-not-foregrounded"
    assert ev.data["stages"] == {"launched": True, "detected": True,
                                 "visible": True, "restored": True,
                                 "foregrounded": False, "verified": False}
    assert "restored-not-foregrounded" in ev.note

    ev2 = _executor_with(tmp_path, _StagedLauncher(foreground=True)).execute(
        "open_app", {"exe_id": "notepad"})
    assert ev2.verified is True
    assert ev2.data["stage_status"] == "foreground-verified"
    assert ev2.data["stages"]["verified"] is True


# ── M-03: relevance — generic tokens alone never win junk ───────────────────

def _row(title, url="", snippet=""):
    return SimpleNamespace(title=title, url=url, snippet=snippet)


def test_weather_junk_rows_lose_to_nothing_not_to_today():
    junk = [_row("CalendarDate", "calendardate.com", "today's date and calendar"),
            _row("TODAY.com - Today Show", "today.com", "today show news videos"),
            _row("Jugantor", "jugantor.com", "bangla newspaper today latest")]
    # "today" appears everywhere — but it is generic; no row carries the
    # discriminative tokens (weather / satkhira), so the set is implausible.
    assert _rows_plausible(junk, "today's weather in Satkhira") is False
    real = [_row("Satkhira weather forecast", "bbc.com/weather",
                 "weather in Satkhira today: light rain"),
            _row("AccuWeather Satkhira", "accuweather.com",
                 "Satkhira, Khulna weather forecast")]
    assert _rows_plausible(real, "today's weather in Satkhira") is True


def test_bitcoin_junk_still_loses_and_generic_only_queries_fallback():
    assert _rows_plausible(
        [_row("TLauncher - minecraft launcher", "tlauncher.org", "free download")],
        "bitcoin price today") is False
    assert _rows_plausible(
        [_row("Bitcoin Price Today", "coinmarketcap.com",
              "bitcoin price today live chart")],
        "bitcoin price today") is True
    # generic-only query (no discriminative token): legacy any-token rule
    assert _rows_plausible([_row("Headlines", "", "today latest news")],
                           "today latest") is True
    assert _rows_plausible([_row("Recipes", "", "pasta bake")],
                           "today latest") is False


# ── MEM-01: extraction backoff cap ──────────────────────────────────────────

def test_extraction_backoff_capped_at_300s():
    from myagent.memory import extract as ex_mod
    assert ex_mod._BACKOFF_CAP_S == 300.0
    assert ex_mod._BACKOFF_BASE_S * 2 ** 20 > ex_mod._BACKOFF_CAP_S  # cap binds


# ── Catalog: Brave Search keyed entry ───────────────────────────────────────

def test_catalog_offers_brave_search_with_secret_ref():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1]
           / "apps/desktop/src/gen1/pages/pages.tsx").read_text(encoding="utf-8")
    assert "@modelcontextprotocol/server-brave-search" in src
    assert "$secret:BRAVE_API_KEY" in src
