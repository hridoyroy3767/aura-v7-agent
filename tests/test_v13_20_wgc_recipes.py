"""v13.20 — Tier 3 pair: WGC window capture + app-recipe memory.

WGC (perception/wgc_capture.py): the Broker now grabs windows through a
selector — Windows.Graphics.Capture first (the window's own surface, clean
even when occluded), mss rectangle-grab as fallback on ANY failure. The
selector records last_source/last_note and the capture_window evidence
carries ``capture_backend`` (+ ``capture_note`` on fallback), so which
path took the picture is never a mystery. The WinRT/D3D11 calls are
Windows-only; the selection/fallback/evidence logic is pinned here with
fakes, and off-Windows the backend must fail loudly by name.

App-recipe memory (orchestration/recipes.py + storage RecipeStore):
successful multi-step runs are remembered against their goal; a similar
future goal (Jaccard ≥ 0.8 on normalized tokens — the app word differing
scores 0.6 and correctly does NOT match) offers the proven sequence to
the planner as an untrusted-framed hint. Capture is ≥2 steps, token-slots
stripped, best-effort (a memory aid never breaks a finished task).
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from myagent.errors import ToolFailed
from myagent.orchestration.recipes import (
    extract_recipe,
    format_hint,
    normalize_goal,
    sanitize_args,
    similarity,
)
from myagent.perception.capture import Broker, Frame
from myagent.perception.wgc_capture import WindowCapture, WgcWindowCapture
from myagent.storage.db import RecipeStore, Store
from myagent.tools import executor as ex_mod
from myagent.tools.executor import Executor

REPO = Path(__file__).resolve().parent.parent


def _frame(title="App"):
    return Frame(png=b"\x89PNG-fake", dpi=96, window_title=title, width=4, height=3)


class FakeOk:
    def __init__(self):
        self.calls = []

    def grab(self, window_title):
        self.calls.append(window_title)
        return _frame(window_title)


class FakeFail:
    def grab(self, window_title):
        raise ToolFailed("COM boom")


# ── WGC selector ───────────────────────────────────────────────────────────
def test_selector_prefers_wgc():
    wgc, mss = FakeOk(), FakeOk()
    sel = WindowCapture(wgc=wgc, fallback=mss)
    frame = sel.grab("Notepad")
    assert sel.last_source == "wgc" and sel.last_note == ""
    assert wgc.calls == ["Notepad"] and mss.calls == []


def test_selector_falls_back_to_mss_with_named_reason():
    mss = FakeOk()
    sel = WindowCapture(wgc=FakeFail(), fallback=mss)
    frame = sel.grab("Notepad")
    assert frame.png == b"\x89PNG-fake"                 # today's behaviour, preserved
    assert sel.last_source == "mss"
    assert "COM boom" in sel.last_note


def test_selector_fallback_failure_propagates():
    sel = WindowCapture(wgc=FakeFail(), fallback=FakeFail())
    with pytest.raises(ToolFailed, match="COM boom"):
        sel.grab("Notepad")
    assert sel.last_source == "mss"


def test_wgc_backend_off_windows_fails_loudly():
    if importlib.util.find_spec("winsdk") is not None \
            and importlib.util.find_spec("pygetwindow") is not None:
        pytest.skip("Windows capture stack present — WGC path is Windows-only")
    with pytest.raises(ToolFailed, match="WGC backend unavailable"):
        WgcWindowCapture().grab("Notepad")


def test_capture_window_evidence_names_the_backend():
    broker = Broker(backend=WindowCapture(wgc=FakeOk(), fallback=FakeOk()))
    ex = Executor()
    ex.broker = broker
    ev = ex_mod._capture_window(ex, {"window": "App",
                                     "session_token": broker.token})
    assert ev["capture_backend"] == "wgc" and "capture_note" not in ev

    broker2 = Broker(backend=WindowCapture(wgc=FakeFail(), fallback=FakeOk()))
    ex.broker = broker2
    ev2 = ex_mod._capture_window(ex, {"window": "App",
                                      "session_token": broker2.token})
    assert ev2["capture_backend"] == "mss"
    assert "COM boom" in ev2["capture_note"]


# ── recipe pure logic ──────────────────────────────────────────────────────
def test_normalize_and_similarity():
    assert normalize_goal("Notepad-এ  KHATA lekho!") == "notepad এ khata lekho"
    assert similarity("a b c d e", "a b c d e") == 1.0
    assert similarity("notepad e save lekho", "word e save lekho") == 0.6
    assert similarity("", "a b") == 0.0


def test_extract_recipe_rules():
    two = [{"verb": "open_app", "args": {"exe_id": "notepad"}},
           {"verb": "type_keys", "args": {"window": "Notepad", "keys": "hi",
                                          "session_token": "SECRET"}}]
    recipe = extract_recipe("notepad e khata lekho", two)
    assert recipe is not None
    assert recipe["app_hint"] == "notepad"              # first naming step wins
    assert recipe["goal_norm"] == "notepad e khata lekho"
    assert "session_token" not in recipe["steps"][1]["args"]   # slots stripped
    assert extract_recipe("goal", two[:1]) is None      # <2 steps: nothing kept
    assert extract_recipe("", two) is None
    assert extract_recipe("goal", [{"verb": ""}, {"verb": ""}]) is None


def test_sanitize_and_hint_bounds():
    out = sanitize_args({"a": "x" * 500, "approval_token": "T", "n": 3})
    assert out == {"a": "x" * 200 + "…", "n": 3}
    recipe = extract_recipe("g", [{"verb": f"v{i}", "args": {"k": "y" * 300}}
                                  for i in range(4)])
    hint = format_hint(recipe)
    assert len(hint) <= 900 and "v0" in hint and "succeeded before" in hint


# ── RecipeStore ────────────────────────────────────────────────────────────
@pytest.fixture()
def recipes(tmp_path):
    return RecipeStore(Store(tmp_path / "t.db"))


def _save(rs, goal, app="Notepad"):
    rec = extract_recipe(goal, [{"verb": "open_app", "args": {"exe_id": "notepad"}},
                                {"verb": "type_keys", "args": {"window": app}}])
    return rs.save(rec["app_hint"], rec["goal"], rec["goal_norm"], rec["steps"])


def test_store_exact_and_fuzzy_match(recipes):
    base = "notepad e amar khata ta lekho ekhon please bondhu aaj"   # 10 tokens
    rid = _save(recipes, base)
    assert recipes.find_match(base)["id"] == rid
    # one word differs in ten → 9/11 ≈ 0.82 ≥ 0.8 → match
    assert recipes.find_match("notepad e amar khata ta lekho ekhon please bondhu kal")["id"] == rid
    # seven of nine shared ≈ 0.78 < 0.8 → no match (threshold is real)
    assert recipes.find_match("notepad e amar khata ta lekho ekhon shobai") is None
    # the app word differs → 0.6-class → never matched across apps
    _save(recipes, "word e amar khata ta lekho ekhon please bondhu aaj", app="Word")
    hit = recipes.find_match(base)
    assert hit["goal"].startswith("notepad")


def test_store_upsert_and_forget(recipes):
    rid = _save(recipes, "some goal here now")
    again = _save(recipes, "some goal here now")
    assert again == rid                                  # upsert, no duplicate
    rows = recipes.list_recipes()
    assert len(rows) == 1 and rows[0]["success_count"] == 2
    assert recipes.forget(goal_norm=normalize_goal("some goal here now")) == 1
    assert recipes.list_recipes() == []
    _save(recipes, "another goal entirely")
    assert recipes.forget(app_hint="notepad") == 1
    assert recipes.forget() == 0                         # both empty deletes nothing


# ── executor verbs ─────────────────────────────────────────────────────────
def test_recipe_verbs_with_attached_store(recipes):
    ex = Executor()
    ex.recipes = recipes
    _save(recipes, "notepad e khata lekho")
    out = ex_mod._list_app_recipes(ex, {})
    assert out["count"] == 1
    row = out["recipes"][0]
    assert row["app"] == "notepad" and row["steps"] == ["open_app", "type_keys"]
    out = ex_mod._forget_recipe(ex, {"goal": "notepad e khata lekho"})
    assert out["forgotten"] == 1


def test_recipe_verbs_fail_loudly_without_store():
    ex = Executor()                                      # recipes=None
    with pytest.raises(ToolFailed, match="not attached"):
        ex_mod._list_app_recipes(ex, {})
    with pytest.raises(ToolFailed, match="not attached"):
        ex_mod._forget_recipe(ex, {"app": "Notepad"})
    ex.recipes = RecipeStore.__new__(RecipeStore)        # attached but empty args guard
    with pytest.raises(ToolFailed, match="needs an app name"):
        ex_mod._forget_recipe(ex, {})


# ── contract surface ───────────────────────────────────────────────────────
def test_recipe_verbs_wired_everywhere():
    assert "list_app_recipes" in ex_mod.TOOLS and "forget_recipe" in ex_mod.TOOLS
    schema = (REPO / "contracts" / "tools.schema.json").read_text(encoding="utf-8")
    assert '"list_app_recipes"' in schema and '"forget_recipe"' in schema
    voice = (REPO / "contracts" / "voice_tools.json").read_text(encoding="utf-8")
    assert '"list_app_recipes"' in voice and '"forget_recipe"' in voice
    registry = {t["verb"]: t for t in
                json.loads((REPO / "contracts" / "tool_registry.json").read_text())}
    assert registry["list_app_recipes"]["risk_class"] == "R0"
    assert registry["forget_recipe"]["risk_class"] == "R1"
    assert registry["list_app_recipes"]["category"] == "Memory"


def test_runtime_capture_and_hint_hooks_exist():
    from myagent.runtime import Runtime
    assert hasattr(Runtime, "_capture_recipe")
    src = Path(Runtime._capture_recipe.__code__.co_filename).read_text(encoding="utf-8") \
        if False else (REPO / "runtime" / "myagent" / "runtime.py").read_text(encoding="utf-8")
    assert "find_match(normalize_goal(text))" in src      # planner-hint wiring
    assert 'kind": "recipe"' in src


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
