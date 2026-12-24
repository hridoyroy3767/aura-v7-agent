"""v9.3 owned-browser routing, REVERSED by v13.11 (user directive 2026-12-24).

"নিজস্ব ব্রাউজারটা বাদ দেওয়া উচিত … আমার যে ক্রোম ব্রাউজার আছে ডিফর যেটা সে
সবসময় ওইটার ভিতরে কাজ করবে" — links and songs now open in THE SYSTEM BROWSER
(the user's own default Chrome) by default: instant, their profile, their
session. managed:true opts back into AURA's own visible browser (read-page
flows); when it is unavailable the system browser opens WITH an honest
fallback note. Results stay verifier-evidence (`shell_accepted: True`).
"""
from __future__ import annotations

from myagent.errors import ToolFailed
from myagent.orchestration.verifier import Verifier
from myagent.tools.executor import TOOLS, Executor


def _ev(verb: str, data: dict) -> dict:
    return {"ok": True, "verified": True, "verb": verb, "ms": 3, "data": data}


class FakeTabView:
    def __init__(self, fail: bool = False, tabs: list | None = None):
        self.fail = fail
        self.opened: list[str] = []
        self.activated: list[str] = []
        self._tabs = tabs if tabs is not None else [
            {"tab_id": "tab-1", "title": "YouTube", "url": "https://www.youtube.com/"}]

    def open(self, url: str) -> dict:
        if self.fail:
            raise ToolFailed("Our browser (Playwright/Chromium) is not available")
        self.opened.append(url)
        return {"tab_id": f"tab-{len(self.opened)}", "title": "t", "url": url}

    def list(self) -> list[dict]:
        return [] if self.fail else [dict(t) for t in self._tabs]

    def activate(self, ref: str) -> dict:
        if self.fail or not self._tabs:
            raise ToolFailed("No AURA tab is open")
        self.activated.append(ref)
        return {"tab_id": self._tabs[0]["tab_id"], "title": self._tabs[0]["title"],
                "url": self._tabs[0]["url"], "activated": True}

    def close(self, ref: str) -> dict:  # pragma: no cover - pinned in v7.8
        return {"closed": True, "tab_id": ref, "title": "", "url": ""}


class FakeLauncher:
    def __init__(self):
        self.uris: list[str] = []

    def start_uri(self, url: str) -> dict:
        self.uris.append(url)
        return {"opened": True, "shell_accepted": True, "uri": url}


class FakeResearcher:
    def search_web(self, query: str, max_results: int = 8) -> dict:
        return {"rows": [{"url": "https://www.youtube.com/watch?v=abc123",
                          "title": "রূপসাগর"}]}


class FakeInputs:
    def __init__(self):
        self.focused: list[str] = []
        self.typed: list[tuple] = []

    def focus(self, window: str) -> dict:
        self.focused.append(window)
        return {"focused": True}

    def type_keys(self, window: str, keys: str) -> dict:
        self.typed.append((window, keys))
        return {"sent": keys}


# ── open_url: the USER'S default browser is the default (v13.11) ────────────

def test_open_url_defaults_to_the_system_browser():
    tv, launcher = FakeTabView(), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["open_url"](ex, {"url": "https://www.youtube.com"})
    assert out["managed"] is False and out.get("backend") != "aura-browser"
    assert out["shell_accepted"] is True
    assert launcher.uris == ["https://www.youtube.com"]  # their Chrome, instantly
    assert tv.opened == []                              # AURA's browser stays shut

def test_open_url_managed_true_opts_into_the_owned_browser():
    tv, launcher = FakeTabView(), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["open_url"](ex, {"url": "https://www.youtube.com", "managed": True})
    assert out["managed"] is True and out["backend"] == "aura-browser"
    assert tv.opened == ["https://www.youtube.com"]
    assert launcher.uris == []


def test_open_url_result_still_verifies_as_evidence():
    tv = FakeTabView()
    ex = Executor(tabview=tv, launcher=FakeLauncher(), research=FakeResearcher())
    out = TOOLS["open_url"](ex, {"url": "https://www.youtube.com"})
    assert Verifier().verify(_ev("open_url", out)).ok


def test_open_url_managed_false_opts_into_the_system_browser():
    tv, launcher = FakeTabView(), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["open_url"](ex, {"url": "https://www.youtube.com", "managed": False})
    assert out["managed"] is False
    assert tv.opened == []
    assert launcher.uris == ["https://www.youtube.com"]


def test_open_url_falls_back_with_an_honest_note_when_owned_browser_is_missing():
    tv, launcher = FakeTabView(fail=True), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["open_url"](ex, {"url": "https://www.youtube.com", "managed": True})
    assert out["managed"] is False and out["backend"] == "system"
    assert "AURA browser" in out["fallback_note"]        # honest, never a fake
    assert launcher.uris == ["https://www.youtube.com"]
    assert Verifier().verify(_ev("open_url", out)).ok


# ── play_youtube: the song opens in the USER'S browser (v13.11) ──────────────

def test_play_youtube_opens_the_video_in_the_system_browser():
    tv, launcher = FakeTabView(), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["play_youtube"](ex, {"query": "রূপসাগর"})
    assert launcher.uris == ["https://www.youtube.com/watch?v=abc123"]  # their Chrome
    assert tv.opened == []                            # AURA's browser never launches
    assert out["found_video"] is True and out["shell_accepted"] is True
    assert Verifier().verify(_ev("play_youtube", out)).ok


def test_play_youtube_opens_the_system_browser_even_when_owned_is_dead():
    tv, launcher = FakeTabView(fail=True), FakeLauncher()
    ex = Executor(tabview=tv, launcher=launcher, research=FakeResearcher())
    out = TOOLS["play_youtube"](ex, {"query": "রূপসাগর"})
    assert tv.opened == []
    assert launcher.uris == ["https://www.youtube.com/watch?v=abc123"]
    assert out["found_video"] is True
    assert Verifier().verify(_ev("play_youtube", out)).ok


# ── switch_browser_tab: owned tabs first, keyboard path unchanged ────────────

def test_switch_browser_tab_prefers_owned_tabs():
    tv, inputs = FakeTabView(), FakeInputs()
    ex = Executor(tabview=tv, inputs=inputs, research=FakeResearcher())
    out = TOOLS["switch_browser_tab"](ex, {"window": "YouTube", "direction": "next"})
    assert out["switched"] is True and out["keys"] == "managed:activate"
    assert tv.activated == ["YouTube"]
    assert inputs.typed == []                # no Ctrl+Tab on anyone's window


def test_switch_browser_tab_keeps_the_keyboard_path_for_system_windows():
    tv, inputs = FakeTabView(tabs=[]), FakeInputs()
    ex = Executor(tabview=tv, inputs=inputs, research=FakeResearcher())
    out = TOOLS["switch_browser_tab"](ex, {"window": "Chrome", "direction": "previous"})
    assert out["keys"] == "^+{TAB}" and out["switched"] is True
    assert inputs.focused == ["Chrome"] and inputs.typed == [("Chrome", "^+{TAB}")]
    assert Verifier().verify(_ev("switch_browser_tab", out)).ok


# ── the tab registry itself: activate resolves refs like close/read_text ─────

def test_tabview_activate_brings_the_named_tab_forward():
    from myagent.tools.tabview import TabView

    class Backend:
        def __init__(self):
            self.activated = []

        def open(self, url):  # pragma: no cover
            return {"tab_id": "tab-1", "title": "t", "url": url}

        def tabs(self):
            return [{"tab_id": "tab-1", "title": "YouTube", "url": "u1"},
                    {"tab_id": "tab-2", "title": "Docs", "url": "u2"}]

        def read_text(self, tab_id):  # pragma: no cover
            return ""

        def close(self, tab_id):  # pragma: no cover
            return None

        def activate(self, tab_id):
            self.activated.append(tab_id)
            return {"tab_id": tab_id, "title": "YouTube", "url": "u1"}

    tv = TabView(backend=Backend())
    out = tv.activate("youtube")
    assert out["activated"] is True and out["tab_id"] == "tab-1"
    assert tv.backend.activated == ["tab-1"]
