"""v13.26.29 — field log 2026-12-29_175821 (HP, v13.26.28): four findings.

1. SEARCH LOOP: search_web returned rows every time (bing, 8 rows) yet
   the model re-searched the SAME question 5–8 times with reworded
   queries instead of answering — the user's "search doesn't work well".
   Fix: exact duplicates are served from memory with a firm note; near
   duplicates execute fresh but carry an escalating LOOP BRAKE note; the
   voice prompt now carries the at-most-twice rule chat already had.
2. VISION TIMEOUTS: screen_click and double_click died at exactly
   120000 ms (E_TIMEOUT). The Gemini vision call used the raw provider
   timeout setting (60..180 s) and locate makes TWO vision calls — the
   stack guaranteed the host deadline. Fix: one shared vision_budget
   (providers honour _complete_remaining; locate's two rungs share 90 s).
3. CLOSE_WINDOW: "current window" resolved to a phantom foreground
   handle absent from the enumeration; PostMessageW refused it and the
   bare refusal became the model's "Windows problem". Fix: a real
   enumerated window beats a phantom fg; SendMessageTimeout fallback;
   the Win32 error code (5 = access denied) is named in the failure.
4. TASKLIST SPAM: the diagnostics poller sent limit=200 while the
   contract caps TaskList at 50 — E_SCHEMA_INVALID every ~2 s in the log.
"""
from __future__ import annotations

import pytest

from myagent.errors import ToolFailed
from myagent.research import providers as P
from myagent.research.search import WebResearcher
from myagent.tools.executor import _close_window, _resolve_target_window
from myagent.tools.window_manager import WindowManager

ROUTER_SRC = open("runtime/myagent/providers/router.py", encoding="utf-8").read()
VISION_SRC = open("runtime/myagent/tools/vision_control.py", encoding="utf-8").read()
WM_SRC = open("runtime/myagent/tools/window_manager.py", encoding="utf-8").read()
EXECUTOR_SRC = open("runtime/myagent/tools/executor.py", encoding="utf-8").read()
SHIM_SRC = open("apps/desktop/src/gen1/lib/shim.ts", encoding="utf-8").read()
VOICE_RS = open("apps/desktop/src-tauri/src/voice.rs", encoding="utf-8").read()


# ── 1. the search-loop brake ─────────────────────────────────────────────────

class _Counting:
    name = "counting-live"

    def __init__(self):
        self.calls: list[str] = []

    def search(self, query, *, news, max_results):
        self.calls.append(query)
        return [P.SearchResult(url="https://example.com/r", title=f"Hit for {query}",
                               snippet="s")]


def test_exact_duplicate_search_served_from_memory():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    first = r.search_web("solar system details")
    second = r.search_web("solar system details")
    assert prov.calls == ["solar system details"]        # ONE network search
    assert second["results"] == first["results"]
    assert "DUPLICATE SEARCH" in second["note"]
    assert "do not search again" in second["note"]


def test_duplicate_match_is_case_and_space_insensitive():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("Best Resources  Black Holes")
    out = r.search_web("best resources black holes")
    assert len(prov.calls) == 1
    assert "DUPLICATE SEARCH" in out["note"]


def test_near_duplicate_gets_fresh_rows_plus_loop_brake_note():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("solar system details")
    out = r.search_web("solar system planets and sun facts")
    assert len(prov.calls) == 2                            # fresh search ran
    assert out["results"]                                  # its OWN rows
    assert "SEARCH LOOP BRAKE" in out["note"]


def test_distinct_questions_are_not_braked():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("capital of France")
    out = r.search_web("weather in Dhaka today")
    assert len(prov.calls) == 2
    assert "note" not in out


def test_news_and_web_do_not_share_the_brake():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("election results")
    out = r.get_latest_news("election results")
    assert len(prov.calls) == 2
    assert "DUPLICATE" not in out.get("note", "")


def test_fixture_provider_never_caches():
    class _Fixture:
        name = "fixture"

        def __init__(self):
            self.calls = 0

        def search(self, query, *, news, max_results):
            self.calls += 1
            return [P.SearchResult(url="https://example.com/f", title="F", snippet="s")]

    prov = _Fixture()
    r = WebResearcher(provider=prov)
    r.search_web("same query")
    r.search_web("same query")
    assert prov.calls == 2


def test_researcher_persists_on_executor():
    # the brake's memory must survive between tool calls: _researcher()
    # used to build a fresh WebResearcher whenever ex.research was None.
    assert "ex.research = WebResearcher()" in EXECUTOR_SRC


def test_voice_prompt_carries_the_at_most_twice_rule():
    assert "search at most TWICE for one question" in VOICE_RS
    assert "never search a third time" in VOICE_RS


# ── 2. the shared vision budget ──────────────────────────────────────────────

def test_vision_budget_tightens_and_restores():
    from myagent.providers import router as R
    assert R._complete_deadline is None
    with R.vision_budget(30.0):
        assert R._complete_remaining(60.0) <= 30.0
        with R.vision_budget(5.0):                      # tighter inner wins
            assert R._complete_remaining(60.0) <= 5.0
        assert R._complete_remaining(60.0) <= 30.0      # outer restored
    assert R._complete_deadline is None


def test_vision_providers_honour_the_budget():
    assert "_complete_remaining(config_timeout(60))" in ROUTER_SRC        # Gemini native
    assert "_complete_remaining(min(self.timeout, 60.0))" in ROUTER_SRC   # OpenAI-compat
    assert "with vision_budget(_VISION_BUDGET_S):" in ROUTER_SRC          # Router walk


def test_locate_rungs_share_one_budget():
    assert "with vision_budget(90.0):" in VISION_SRC


# ── 3. close_window: phantom foreground + honest refusal ─────────────────────

OWN = {"hwnd": 111, "pid": 999, "title": "AURA", "cls_name": "TauriWindow"}
CHROME = {"hwnd": 222, "pid": 555, "title": "YouTube - Google Chrome",
          "cls_name": "Chrome_WidgetWin_1"}


class _FakeApi:
    def __init__(self, fg, windows, close_ok=True, close_error=0):
        self._fg = fg
        self._windows = windows
        self._close_ok = close_ok
        self.last_close_error = close_error

    def get_foreground(self):
        return self._fg

    def enum_windows(self):
        return list(self._windows)

    def close_window(self, hwnd):
        return self._close_ok

    def is_window(self, hwnd):
        return True


def _mgr(fg, windows, **kw):
    return WindowManager(api=_FakeApi(fg, windows, **kw))


def test_phantom_foreground_prefers_real_enumerated_window():
    # field case: fg=999 not in the enumeration at all (transient handle)
    got = _resolve_target_window(_mgr(999, [OWN, CHROME]), "current window")
    assert got == (222, CHROME["title"])


def test_phantom_foreground_trusted_when_enumeration_empty():
    got = _resolve_target_window(_mgr(999, []), "current window")
    assert got == (999, "current window")


def test_close_refusal_names_the_win32_reason(monkeypatch):
    mgr = _mgr(999, [OWN, CHROME], close_ok=False, close_error=5)
    monkeypatch.setattr("myagent.tools.window_manager.WindowManager",
                        lambda: mgr)
    with pytest.raises(ToolFailed) as ei:
        _close_window(object(), {"window": "current window"})
    msg = str(ei.value)
    assert "access denied" in msg
    assert CHROME["title"] in msg


def test_close_window_has_sendmessage_fallback_and_error_capture():
    assert "SendMessageTimeoutW" in WM_SRC
    assert "last_close_error" in WM_SRC


# ── 4. TaskList poller respects the contract cap ─────────────────────────────

def test_shim_tasklist_limit_within_contract():
    assert "limit: 200" not in SHIM_SRC
    assert "'/records/tasks', { limit: 50 }" in SHIM_SRC
