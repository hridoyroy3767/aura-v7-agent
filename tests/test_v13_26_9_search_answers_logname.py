"""v13.26.9 — permanent search answers + session-log start→stop naming.

Field session 2026-12-27 (HP): search returned 10 rows yet the agent
answered "সুনির্দিষ্টভাবে পেলাম না" for the Bengali date, the share-market
status and the USD/BDT rate, and told the user to go check websites — and
the same answer rendered twice. Root causes fixed here:
  1. No deterministic Bengali date existed anywhere (now computed).
  2. Snippets alone lacked the exact figures; nothing fetched result pages
     (now the top pages ride along as bounded excerpts).
  3. Session logs were named by start time only (now start_to-end at stop).
  4. The same reply rendered twice via chat+voice (frontend dedupe, tested
     in transcript.test.ts).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from myagent import bengali_calendar, session_log
from myagent.providers import router
from myagent.tools import status

DHAKA = timezone(timedelta(hours=6))
T0 = datetime(2026, 12, 27, 16, 45, 30, tzinfo=DHAKA)
T1 = datetime(2026, 12, 27, 16, 52, 5, tzinfo=DHAKA)


# ── Bengali calendar ────────────────────────────────────────────────────────
KNOWN = [
    (date(2026, 12, 27), (13, "Poush", "পৌষ", 1433)),
    (date(2026, 4, 14), (1, "Boishakh", "বৈশাখ", 1433)),    # Pohela Boishakh
    (date(2026, 1, 1), (18, "Poush", "পৌষ", 1432)),
    (date(2024, 4, 14), (1, "Boishakh", "বৈশাখ", 1431)),
    (date(2024, 4, 13), (30, "Choitro", "চৈত্র", 1430)),     # day before Noboborsho
    (date(2024, 2, 29), (16, "Falgun", "ফাল্গুন", 1430)),    # leap February
    (date(2023, 2, 28), (15, "Falgun", "ফাল্গুন", 1429)),    # 21 Feb = 8 Falgun
    (date(2023, 3, 15), (1, "Choitro", "চৈত্র", 1429)),
]


@pytest.mark.parametrize("moment,expected", KNOWN)
def test_bengali_conversion_known_dates(moment, expected):
    assert bengali_calendar.bengali_date(moment) == expected


def test_bengali_text_uses_bangla_digits():
    text = bengali_calendar.bengali_date_text(date(2026, 12, 27))
    assert "১৩ পৌষ ১৪৩৩ বঙ্গাব্দ" in text
    assert "(13 Poush 1433)" in text


def test_clock_block_carries_the_bengali_date():
    block = router._local_time_block(datetime(2026, 12, 27, 21, 37, tzinfo=DHAKA))
    assert "13 Poush 1433" in block and "বঙ্গাব্দ" in block
    assert "no search needed" in block


def test_status_carries_the_bengali_date():
    fields = status._local_time_fields(datetime(2026, 12, 27, 21, 37, tzinfo=DHAKA))
    assert fields["bengali_date"] == "১৩ পৌষ ১৪৩৩ বঙ্গাব্দ (13 Poush 1433)"


def test_planner_prompt_demands_page_reads_and_no_repeats():
    assert "Never repeat the same tool call" in router.SECURITY_PREAMBLE
    messages = router.build_messages("today dollar rate", tools=[])
    text = "\n".join(str(getattr(m, "content", None)
                         or (m.get("content") if isinstance(m, dict) else m))
                     for m in messages)
    assert "most promising result URL" in text


# ── Page-excerpt enrichment ─────────────────────────────────────────────────
def _rows(n=3):
    return [{"title": f"T{i}", "url": f"https://example.com/{i}",
             "snippet": f"S{i}", "published": ""} for i in range(n)]


class _FakeProvider:
    def __init__(self, rows, name="fake-live"):
        self._rows = rows
        self.name = name

    def search(self, query, *, news=False, max_results=8):
        # providers return SearchResult-shaped objects; _shape reads attrs
        return [SimpleNamespace(title=r["title"], url=r["url"],
                                snippet=r["snippet"], published=r["published"])
                for r in self._rows]


def _researcher(reader, provider=None):
    from myagent.research.search import WebResearcher
    return WebResearcher(provider=provider or _FakeProvider(_rows(3)),
                         page_reader=reader)


def test_top_four_result_pages_are_fetched_as_excerpts():
    # v13.26.35: two → four (price figure sat on pages 3-4 in the field).
    fetched = []

    def reader(url):
        fetched.append(url)
        return {"text": f"PAGE BODY from {url} USD BDT 119.50"}

    out = _researcher(reader, provider=_FakeProvider(_rows(5))).search_web("usd to bdt rate today")
    assert fetched == [f"https://example.com/{i}" for i in range(4)]
    rows = out["results"]
    assert rows[0]["excerpt"].startswith("PAGE BODY")
    assert "119.50" in rows[0]["excerpt"]
    assert rows[3]["excerpt"]
    assert not rows[4].get("excerpt")          # only the top four are fetched


def test_fixture_provider_never_fetches_pages():
    calls = []
    researcher = _researcher(lambda url: calls.append(url) or {"text": "x"},
                             provider=_FakeProvider(_rows(2), name="fixture"))
    out = researcher.search_web("anything")
    assert calls == []
    assert all(not r.get("excerpt") for r in out["results"])


def test_a_dead_page_never_kills_the_search():
    def dead(url):
        raise RuntimeError("connection reset")

    out = _researcher(dead).search_web("bangladesh share market today")
    assert len(out["results"]) == 3                     # snippets still answer
    assert all(not r.get("excerpt") for r in out["results"])


def test_excerpts_reach_the_citation_locked_prompt():
    from myagent.research.summarize import compose
    rows = _rows(1)
    rows[0]["excerpt"] = "DSEX index closed at 5,432.10 today"
    prompt = "\n".join(compose("share market update", rows, news=False))
    assert "Page text:" in prompt
    assert "5,432.10" in prompt


def test_compose_answers_in_the_users_language_not_the_query_language():
    # v13.26.35 field screenshot: Bangla question, English-rewritten
    # search query → English answer. The caller's lang must win.
    from myagent.research.summarize import compose
    rows = _rows(1)
    q = "Samsung Galaxy A55 price in Bangladesh 2026"
    system_bn, _ = compose(q, rows, news=False, lang="bn")
    assert "Answer in Bangla" in system_bn
    system_en, _ = compose(q, rows, news=False, lang="en")
    assert "Answer in English" in system_en
    system_none, _ = compose(q, rows, news=False)
    assert "same language as the question" in system_none


def test_executor_wires_the_browser_page_reader():
    from myagent.research.search import WebResearcher
    from myagent.tools import executor
    researcher = WebResearcher(provider=_FakeProvider(_rows(1)))
    browser = SimpleNamespace(read_page=lambda url: {"text": "body"})
    ex = SimpleNamespace(research=researcher, browser=browser)
    assert executor._researcher(ex).page_reader is browser.read_page


# ── Session log: one file, start→stop name ──────────────────────────────────
def test_stop_renames_to_start_to_end(tmp_path):
    path = session_log.start_session_log(home=tmp_path, now=T0)
    assert path.name == "session-2026-12-27_164530.log"   # running: start-only
    session_log.stop_session_log(now=T1)
    final = tmp_path / "logs" / "session-2026-12-27_164530_to-165205.log"
    assert final.exists() and not path.exists()
    text = final.read_text(encoding="utf-8")
    # end banner + a real duration (monotonic-based, so no exact value here)
    assert "session end" in text and "· duration" in text


def test_rename_across_midnight_uses_full_end_stamp(tmp_path):
    start = datetime(2026, 12, 27, 23, 59, 0, tzinfo=DHAKA)
    end = datetime(2026, 12, 28, 0, 1, 0, tzinfo=DHAKA)
    session_log.start_session_log(home=tmp_path, now=start)
    session_log.stop_session_log(now=end)
    assert (tmp_path / "logs"
            / "session-2026-12-27_235900_to-2026-12-28_000100.log").exists()


def test_rename_collision_gets_numeric_suffix(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    (logs / "session-2026-12-27_164530_to-165205.log").write_text(
        "earlier session", encoding="utf-8")
    session_log.start_session_log(home=tmp_path, now=T0)
    session_log.stop_session_log(now=T1)
    assert (logs / "session-2026-12-27_164530_to-165205_2.log").exists()
    assert (logs / "session-2026-12-27_164530_to-165205.log").read_text(
        encoding="utf-8") == "earlier session"           # never overwritten
