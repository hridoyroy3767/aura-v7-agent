"""v13.25.12 — senior re-audit fixes (calculator DoS, verifier coverage,
Bangla calm lexicon, Firefox profile flag injection).

Each fix was found by reading the shipped code, not by guessing:

- `_calculate` refused right-nested towers (9**9**9) but LEFT-nested
  ((9**1000)**1000)**1000 passed every exponent check and asked Python
  for a ~3-billion-bit integer (hang/OOM before any size check ran).
- 19 of 82 executor verbs had no verifier evidence shape, so successful
  runs (lock_pc, calculate, open_folder, ...) reported "uncertain".
- Bangla "আমি শান্ত আছি" matched no calm marker and fell through to neutral.
- `browser_profile_arg("firefox", name)` put the name raw after "-P": a
  name starting with "-" would be parsed by Firefox as a flag.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion.text_emotion import analyze_text  # noqa: E402
from myagent.orchestration.verifier import _REQUIRED, Verifier  # noqa: E402
from myagent.tools import executor as ex_mod  # noqa: E402
from myagent.tools.apps import browser_profile_arg  # noqa: E402
from myagent.tools.executor import TOOLS, Executor, ToolFailed  # noqa: E402


# ── calculator: left-nested power towers ─────────────────────────────────────

def test_calculate_refuses_left_nested_power_towers():
    ex = Executor()
    for bad in ("((9**1000)**1000)**1000", "(9**1000)**1000", "(2**10)**10",
                "((1+1)**1000)**1000"):
        with pytest.raises(ToolFailed):
            ex_mod._calculate(ex, {"expression": bad})


def test_calculate_still_allows_plain_powers_and_arithmetic_bases():
    ex = Executor()
    assert ex_mod._calculate(ex, {"expression": "(1+2)**3"})["result"] == 27
    assert ex_mod._calculate(ex, {"expression": "2**10"})["result"] == 1024
    assert ex_mod._calculate(ex, {"expression": "(9**2)+1"})["result"] == 82


def test_calculate_refuses_oversized_expressions():
    ex = Executor()
    with pytest.raises(ToolFailed):
        ex_mod._calculate(ex, {"expression": "1+" * 150 + "1"})
    with pytest.raises(ToolFailed):
        ex_mod._calculate(ex, {"expression": "+".join(["9"] * 120)})


# ── verifier: full shape coverage + the new rules actually discriminate ─────

def _verify(verb, data):
    return Verifier().verify(
        {"ok": True, "verified": True, "verb": verb, "data": data, "ms": 1}).status


def test_every_implemented_verb_has_a_verifier_shape():
    # run_shell is contract-DENY and intentionally has no executor either.
    assert set(TOOLS) <= set(_REQUIRED)
    assert len(_REQUIRED) == len(TOOLS) == 86  # v13.26.26: +double_click +new_browser_tab


@pytest.mark.parametrize("verb,data", [
    ("lock_pc", {"locked": True}),
    ("calculate", {"expression": "2+2", "result": 4}),
    ("browser_key", {"window": "Chrome", "action": "refresh", "keys_sent": "F5"}),
    ("forget_recipe", {"forgotten": True, "app": "chrome", "goal": "mute"}),
    ("get_clipboard", {"text": "abc", "characters": 3}),
    ("list_app_recipes", {"count": 1, "recipes": [{"app": "chrome"}]}),
    ("list_windows", {"count": 1, "windows": [{"title": "x"}]}),
    ("office_insert_text", {"document": "a.docx", "inserted_chars": 5,
                            "expected_chars": 5, "via": "live-word-com"}),
    ("office_set_cell", {"workbook": "b.xlsx", "sheet": "S1", "address": "A1",
                         "value_set": 7, "via": "live-excel-com"}),
    ("office_status", {"word": {"app": "Word", "running": True, "documents": []},
                       "excel": {"app": "Excel", "running": False, "documents": []},
                       "via": "live-office-com"}),
    ("play_media", {"path": "C:/a.mp3", "opened": True, "from_folder": False,
                    "note": "opened with the default player (no player tracking)"}),
    ("read_document", {"path": "C:/a.pdf", "format": "PDF", "characters": 12,
                       "text": "hello world!", "truncated": False}),
    ("read_image_file", {"path": "C:/a.png", "description": "a cat", "label": "shot"}),
    ("search_browser", {"url": "https://www.google.com/search?q=x", "shell_accepted": True}),
    ("search_files", {"query": "q", "count": 1, "matches": ["C:/a.txt"], "truncated": False}),
    ("set_clipboard", {"characters": 3}),
    ("set_reminder", {"id": "r1", "text": "call", "due_at": "2026-12-27T09:00", "pending": True}),
    ("set_window_state", {"window": "Notepad", "state_before": "normal",
                          "state_after": "minimized", "applied": True}),
])
def test_new_shapes_accept_real_handler_evidence(verb, data):
    assert _verify(verb, data) == "ok", verb


def test_open_folder_ok_only_when_foreground_verified():
    base = {"folder": "C:/Users/x/Downloads", "opened": True,
            "path": "C:/Users/x/Downloads", "pid": 4242}
    assert _verify("open_folder", {**base, "activation": {"success": True}}) == "ok"
    assert _verify("open_folder", {**base, "activation": {"success": False}}) == "uncertain"
    # No activation verdict at all: the verifier defers to the executor's
    # verified flag BY DESIGN — and the executor marks window verbs without
    # an activation verdict verified=False, which is the real-world combo:
    no_verdict = {"ok": True, "verified": False, "verb": "open_folder",
                  "data": base, "ms": 1}
    assert Verifier().verify(no_verdict).status == "uncertain"


@pytest.mark.parametrize("verb,data", [
    ("lock_pc", {"locked": False}),
    ("calculate", {"expression": "x", "result": float("nan")}),
    ("calculate", {"expression": "x", "result": float("inf")}),
    ("calculate", {"expression": "x", "result": "4"}),
    ("get_clipboard", {"text": "abc", "characters": 9}),
    ("list_windows", {"count": 2, "windows": [{"title": "x"}]}),
    ("search_files", {"query": "q", "count": 3, "matches": ["a"], "truncated": False}),
    ("office_insert_text", {"document": "a.docx", "inserted_chars": 4,
                            "expected_chars": 5, "via": "live-word-com"}),
    ("set_window_state", {"window": "N", "state_before": "normal",
                          "state_after": "floating", "applied": True}),
    ("set_reminder", {"id": "r1", "text": "t", "due_at": "soon", "pending": False}),
    ("play_media", {"path": "C:/a.mp3", "opened": False, "from_folder": False, "note": "n"}),
])
def test_new_shapes_still_reject_weak_evidence(verb, data):
    assert _verify(verb, data) == "uncertain", verb


# ── Bangla calm lexicon ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "আমি একদম শান্ত আর স্বস্তিতে আছি",
    "আমি শান্ত আছি",
    "সব ঠিক আছে, আমি শান্ত",
    "স্বস্তি লাগছে এখন",
])
def test_bangla_calm_phrases_read_as_calm(text):
    assert analyze_text(text).primary == "calm", text


def test_shanti_treaty_is_not_an_emotion():
    # Word-boundary matching: "শান্তি চুক্তি" must NOT trip the bare "শান্ত".
    assert analyze_text("শান্তি চুক্তি সম্পর্কে খবর পড়ো").primary == "neutral"
    assert analyze_text("নোটপ্যাড খোলো").primary == "neutral"


# ── Firefox profile flag injection ───────────────────────────────────────────

@pytest.mark.parametrize("bad", ["-no-remote", "--headless", "a/b", "a\\b", " Work", ""])
def test_firefox_profile_name_cannot_smuggle_flags(bad):
    with pytest.raises(ToolFailed):
        browser_profile_arg("firefox", bad)


def test_legitimate_profile_names_still_work():
    assert browser_profile_arg("firefox", "Work") == ["-P", "Work"]
    assert browser_profile_arg("firefox", "হৃদয়") == ["-P", "হৃদয়"]
