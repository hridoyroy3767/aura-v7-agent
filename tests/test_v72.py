"""v7.2 (ADR-028) — the PC-control verbs: adjust_volume, play_youtube, list_browser_tabs.

The user's requirement was plain: "ভলিউম কম করো" lowers the volume, "অমুক গানটা চালাও"
plays that song, "ট্যাবগুলো দেখাও" lists the tabs. Each verb is tested against an
injected backend; without one it must fail loudly, never simulate success.
"""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from myagent.errors import AuraError, Code, ToolFailed
from myagent.policy.policy import PolicyEngine
from myagent.tools.executor import Executor
from myagent.tools.media import MediaLauncher
from myagent.tools.system import SystemControl
from myagent.tools.windows_uia import Uia

ROOT = pathlib.Path(tempfile.gettempdir()) / "aura_test_v72"
ROOT.mkdir(parents=True, exist_ok=True)


class FakeAudio:
    def __init__(self, level=40, muted=False):
        self.level, self.muted = level, muted

    def get_level(self):
        return self.level

    def set_level(self, level):
        self.level = max(0, min(100, int(level)))
        return self.level

    def get_mute(self):
        return self.muted

    def set_mute(self, muted):
        self.muted = bool(muted)
        return self.muted


def test_adjust_volume_moves_relative_to_the_level_the_os_reports():
    ctl = SystemControl(backend=FakeAudio(level=40))
    down = ctl.adjust_volume(-15)
    assert down == {"level": 25, "previous": 40, "requested_delta": -15, "applied_delta": -15}
    up = ctl.adjust_volume(100)                 # clamped at the top
    assert up["level"] == 100 and up["applied_delta"] == 75


def test_adjust_volume_rejects_zero_and_out_of_range_deltas():
    ctl = SystemControl(backend=FakeAudio())
    for bad in (0, 101, -101, "৫", 2.5):
        try:
            ctl.adjust_volume(bad)
        except AuraError as exc:
            assert exc.code is Code.E_SCHEMA_INVALID
        else:
            raise AssertionError(f"delta {bad!r} must be refused")


def test_adjust_volume_fails_loudly_without_an_audio_backend():
    try:
        SystemControl().adjust_volume(-10)
    except ToolFailed as exc:
        assert "pycaw" in str(exc)
    else:
        raise AssertionError("no backend must not pretend to change anything")


class FakeLauncher:
    def __init__(self):
        self.opened = []

    def start_uri(self, url):
        self.opened.append(url)
        return {"uri": url}


class FakeResearcher:
    def __init__(self, rows=None, boom=None):
        self.rows, self.boom = rows or [], boom

    def search_web(self, query, max_results=8):
        if self.boom:
            raise self.boom
        return {"rows": self.rows, "query": query}


def test_play_youtube_opens_the_matching_video_when_the_search_finds_one():
    launcher = FakeLauncher()
    researcher = FakeResearcher(rows=[
        {"url": "https://example.com/blog", "title": "not a video"},
        {"url": "https://www.youtube.com/watch?v=abc123", "title": "রূপসাগর — full song"},
    ])
    out = MediaLauncher(researcher=researcher, launcher=launcher, direct_resolver=lambda q: None).play_youtube("রূপসাগর")
    assert out["found_video"] is True
    assert out["url"] == "https://www.youtube.com/watch?v=abc123" == launcher.opened[-1]
    assert out["title"].startswith("রূপসাগর")


def test_play_youtube_falls_back_to_normal_youtube_search_when_nothing_matches():
    # v13.11 (user field feedback 2026-12-24): the constructed embed?listType=
    # search player is GONE — AURA never invents a YouTube URL. The NORMAL
    # YouTube search page opens in the user's own browser (their Chrome), with
    # an honest note; the earlier v9.7 complaint (dead-end page + "play it
    # yourself") is answered by the note, not by a fake player.
    launcher = FakeLauncher()
    researcher = FakeResearcher(rows=[{"url": "https://example.com/x", "title": "x"}])
    out = MediaLauncher(researcher=researcher, launcher=launcher, direct_resolver=lambda q: None).play_youtube("অজানা গান")
    assert out["found_video"] is False
    assert out["url"].startswith("https://www.youtube.com/results?search_query=")
    assert launcher.opened[-1] == out["url"]
    assert out["error_note"] and "search results were opened" in out["error_note"]


def test_play_youtube_still_opens_somewhere_when_the_search_endpoint_is_down():
    launcher = FakeLauncher()
    researcher = FakeResearcher(boom=RuntimeError("network unreachable"))
    out = MediaLauncher(researcher=researcher, launcher=launcher, direct_resolver=lambda q: None).play_youtube("টুকরো")
    assert out["found_video"] is False
    assert "network unreachable" in out["search_error"]
    assert out["url"].startswith("https://www.youtube.com/results?search_query=")


def test_play_youtube_returns_the_numbered_list_and_plays_index_2_on_request():
    # "ফার্স্ট/সেকেন্ড/থার্ড গানটি চালাও" — the follow-up maps to the numbered list.
    launcher = FakeLauncher()
    researcher = FakeResearcher(rows=[
        {"url": "https://www.youtube.com/watch?v=first01", "title": "One"},
        {"url": "https://www.youtube.com/watch?v=second2", "title": "Two"},
        {"url": "https://www.youtube.com/watch?v=third03", "title": "Three"},
    ])
    m = MediaLauncher(researcher=researcher, launcher=launcher, direct_resolver=lambda q: None)
    out = m.play_youtube("গান")
    assert [r["index"] for r in out["results"]] == [1, 2, 3]
    assert out["played_index"] == 1 and out["url"].endswith("first01")
    out2 = m.play_youtube("গান", index=2)
    assert out2["played_index"] == 2
    assert out2["url"].endswith("second2")
    assert launcher.opened[-1] == out2["url"]


def test_play_youtube_index_out_of_range_says_how_many_were_found():
    researcher = FakeResearcher(rows=[
        {"url": "https://www.youtube.com/watch?v=only0001", "title": "Only"},
    ])
    m = MediaLauncher(researcher=researcher, launcher=FakeLauncher(), direct_resolver=lambda q: None)
    try:
        m.play_youtube("গান", index=3)
    except AuraError as exc:
        assert "only 1" in str(exc)
    else:  # pragma: no cover — honesty contract
        raise AssertionError("index out of range must raise, not silently pick")


def test_play_youtube_rejects_a_bad_index_shape():
    m = MediaLauncher(researcher=FakeResearcher(), launcher=FakeLauncher(), direct_resolver=lambda q: None)
    for bad in (0, 9, "2", True):
        try:
            m.play_youtube("গান", index=bad)
        except AuraError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"index {bad!r} must be rejected")


def test_play_youtube_refuses_empty_and_oversized_queries():
    m = MediaLauncher(researcher=FakeResearcher(), launcher=FakeLauncher(), direct_resolver=lambda q: None)
    for bad in ("", " x", "y" * 121, 42):
        try:
            m.play_youtube(bad)
        except AuraError as exc:
            assert exc.code is Code.E_SCHEMA_INVALID
        else:
            raise AssertionError(f"query {bad!r} must be refused")


class FakeUiaBackend:
    def __init__(self, per_fragment=None):
        self.per_fragment = per_fragment or {}

    def find(self, window_title, name, control_type):
        raise ToolFailed("not used in this test")

    def invoke(self, element):
        raise ToolFailed("not used in this test")

    def set_text(self, element, text):
        raise ToolFailed("not used in this test")

    def describe(self, element):
        raise ToolFailed("not used in this test")

    def get_text(self, element):
        raise ToolFailed("not used in this test")

    def list_tabs(self, window_title):
        if window_title in self.per_fragment:
            return self.per_fragment[window_title]
        return []


def test_list_browser_tabs_reports_every_matched_window_and_tab_title():
    backend = FakeUiaBackend({
        "Google Chrome": [("AURA Docs — Google Chrome", ["AURA Docs", "YouTube"])],
        "Microsoft Edge": [("Bank — Microsoft Edge", ["Bank"])],
    })
    out = Uia(backend=backend).list_tabs()
    assert out["count"] == 3
    titles = {w["title"]: w["tabs"] for w in out["windows"]}
    assert titles["AURA Docs — Google Chrome"] == ["AURA Docs", "YouTube"]
    assert titles["Bank — Microsoft Edge"] == ["Bank"]


def test_list_browser_tabs_is_an_honest_failure_when_no_browser_is_open():
    try:
        Uia(backend=FakeUiaBackend()).list_tabs()
    except ToolFailed as exc:
        assert "browser" in str(exc)
    else:
        raise AssertionError("an empty inventory must not look like zero tabs found")


def test_the_executor_registry_offers_the_new_verbs_through_the_gate():
    eng = PolicyEngine(allow_roots=(ROOT.resolve(),))
    ex = Executor(engine=eng, trash_dir=ROOT / "trash",
                  system=SystemControl(backend=FakeAudio(level=50)))
    ev = ex.execute("adjust_volume", {"delta": -10})
    assert ev.ok and ev.data["level"] == 40 and ev.data["previous"] == 50
    ev2 = ex.execute("get_volume", {})
    assert ev2.data == {"level": 40, "muted": False}
