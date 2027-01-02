"""v13.26.36 — field logs 2026-12-30_104537 / _111609 (HP): the screen
failures behind "scroll doesn't work, click goes to the wrong place,
agent says it can't see any window".

1. WINDOW MATCH: scroll/focus on 'chrome' failed with
   "no window matches 'chrome'" — WindowsInputBackend._match was a
   case-SENSITIVE substring ('chrome' not in '… — Google Chrome'),
   had no launch-settle wait, and executor._scroll (unlike _focus)
   never resolved the token through WindowManager. Fix: casefolded
   match + bounded appearance poll + visible titles in refusals +
   _resolved_input_window shared by focus/scroll/move/type/click_at.
2. SEARCH LOOP (voice): one price question was reworded-searched 6
   times (~5 s network each); the soft LOOP BRAKE note was ignored.
   Fix: at 2+ similar searches the latest similar result is served
   from memory with a STOP note.
3. CDP LOG NOISE: every excerpt fetch WARNING-logged the cooldown-
   cached probe miss. Cooldown hits are now DEBUG; only a freshly
   probed failure warns.
Plus: screen_click/double_click now session-log target + landing
point (the wrong-place report was undiagnosable without it).
"""
from __future__ import annotations

import logging
import sys
import types as _types
from types import SimpleNamespace

import pytest

from myagent.errors import ToolFailed
from myagent.research import providers as P
from myagent.research.search import WebResearcher


def _win(title, visible=True):
    # v13.26.47: rows are WindowManager enumeration dicts now.
    return {"hwnd": 1, "pid": 9, "title": title, "visible": visible, "iconic": False}


# ── 1. window matching ──────────────────────────────────────────────────────

def test_match_is_case_insensitive():
    from myagent.tools.windows_input import WindowsInputBackend
    wins = [_win("Samsung Galaxy - Google Chrome"), _win("Notepad")]
    assert WindowsInputBackend._matching(wins, "chrome") == [wins[0]]
    assert WindowsInputBackend._matching(wins, "CHROME") == [wins[0]]
    assert WindowsInputBackend._matching(wins, "google chrome") == [wins[0]]
    assert WindowsInputBackend._matching(wins, "firefox") == []


def test_match_refusal_lists_open_titles(monkeypatch):
    from myagent.tools.windows_input import WindowsInputBackend

    class _FakeWM:
        def _require(self):
            class _Api:
                def get_window_rect(self, h):
                    return (0, 0, 800, 600)
            return _Api()

        def enumerate_windows(self):
            return [_win("Docs - Google Chrome"), _win("Notepad")]

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _FakeWM)
    backend = WindowsInputBackend()
    backend._MATCH_WAIT_S = 0.0
    with pytest.raises(ToolFailed) as exc:
        backend._match("calculator")
    msg = str(exc.value)
    assert "no window matches 'calculator'" in msg
    assert "Google Chrome" in msg and "Notepad" in msg


def test_match_waits_for_a_just_launched_window(monkeypatch):
    # v13.26.47: windows_input enumerates via WindowManager (ctypes) now —
    # pygetwindow returned [] inside the frozen sidecar on HP.
    from myagent.tools.windows_input import WindowsInputBackend
    calls = {"n": 0}

    def row(title):
        return {"hwnd": 1, "pid": 9, "title": title, "visible": True, "iconic": False}

    class _FakeWM:
        def _require(self):
            class _Api:
                def get_window_rect(self, h):
                    return (0, 0, 800, 600)
            return _Api()

        def enumerate_windows(self):
            calls["n"] += 1
            if calls["n"] < 3:
                return [row("Notepad")]
            return [row("Notepad"), row("New Tab - Google Chrome")]

    monkeypatch.setattr("myagent.tools.window_manager.WindowManager", _FakeWM)
    backend = WindowsInputBackend()
    found = backend._match("chrome")
    assert found.title == "New Tab - Google Chrome"


def test_scroll_resolves_window_title_like_focus(monkeypatch):
    from myagent.tools import executor as ex_mod

    seen = {}

    class _Inputs:
        def scroll(self, window, x, y, amount):
            seen["window"] = window
            return {"window": window, "scrolled": True}

    monkeypatch.setattr(ex_mod, "_resolve_target_window",
                        lambda mgr, raw: (42, "Real Chrome Title - Google Chrome"))
    out = ex_mod._scroll(SimpleNamespace(inputs=_Inputs()),
                         {"window": "chrome", "x": 1, "y": 2, "amount": 3})
    assert seen["window"] == "Real Chrome Title - Google Chrome"
    assert out["scrolled"] is True


# ── 2. search-loop escalation ───────────────────────────────────────────────

class _Counting:
    name = "bing"

    def __init__(self):
        self.calls: list[str] = []

    def search(self, query, *, news, max_results):
        self.calls.append(query)
        return [P.SearchResult(url="https://example.com/a", title=f"T:{query}",
                                snippet="s", published=None)]


def test_second_similar_reword_still_searches_fresh():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("solar system details")
    out = r.search_web("solar system planets details")
    assert len(prov.calls) == 2
    assert "SEARCH LOOP BRAKE" in out["note"]


def test_third_similar_is_served_from_memory_with_stop_note():
    prov = _Counting()
    r = WebResearcher(provider=prov)
    r.search_web("solar system details")
    r.search_web("solar system planets details")
    out = r.search_web("solar system details facts")
    assert len(prov.calls) == 2                      # no third network search
    assert "STOP SEARCHING" in out["note"]
    assert "DUPLICATE SEARCH" in out["note"]
    assert out["results"]                            # rows still answered from


# ── 3. CDP cooldown log level ───────────────────────────────────────────────

class _FakeHttp:
    def read(self, url):
        return "fallback-page"


def test_cooldown_probe_miss_is_debug_not_warning(caplog):
    from myagent.tools import browser_cdp as C

    def boom(url, timeout=1.0):
        raise AssertionError("probe must not run during cooldown")

    backend = C.CdpBackend(fallback=_FakeHttp(), _http_get=boom,
                           _now=lambda: 1000.0)
    backend._probe_failed_at = 999.0          # probed 1 s ago, 20 s cooldown
    with caplog.at_level(logging.DEBUG):
        out = backend.read("https://example.com")
    assert out == "fallback-page"
    assert "cdp read failed" not in caplog.text


def test_fresh_probe_failure_still_warns_once(caplog):
    from myagent.tools import browser_cdp as C

    def refused(url, timeout=1.0):
        raise OSError("connection refused")

    backend = C.CdpBackend(fallback=_FakeHttp(), _http_get=refused,
                           _now=lambda: 1000.0)
    with caplog.at_level(logging.DEBUG):
        out = backend.read("https://example.com")
        out2 = backend.read("https://example.com/2")   # cooldown now: silent
    assert out == out2 == "fallback-page"
    assert caplog.text.count("cdp read failed") == 1
