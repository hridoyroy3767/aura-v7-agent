"""v13.25 — Emotion & Empathy System.

Pins the honest contract:
- detection reads the user's own words (Bangla + English lexicon + punctuation);
- thin/neutral evidence yields NO steering (the model is never told a
  guessed emotion);
- voice energy only re-weights candidates that words already produced —
  loudness alone can never invent "angry";
- context trends (repeated frustration, sustained low mood) strengthen a
  reading but never create one from neutral words;
- nothing is persisted: state is in-memory, the only store row is the
  on/off prefs key, and the diagnostics log is the only record;
- the Settings toggle gates every path (chat hint, voice hook);
- the hint reaches the planner AFTER the Soul, still under the preamble.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion import EmotionEngine, analyze_text  # noqa: E402
from myagent.emotion.context_analyzer import analyze_context  # noqa: E402
from myagent.emotion.emotion_fusion import fuse  # noqa: E402
from myagent.emotion.emotion_settings import (  # noqa: E402
    load_emotion_prefs, save_emotion_prefs)
from myagent.emotion.voice_emotion import analyze_voice_features  # noqa: E402


# ── text detection ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("আজ আমার রেজাল্ট অনেক ভালো হয়েছে", "happy"),
    ("আজকে আমার মনটা ভালো নেই", "sad"),
    ("কতবার বললাম, এটা ঠিকভাবে কাজ করছে না!", "frustrated"),
    ("আসলে কোনটা করব বুঝতে পারছি না", "confused"),
    ("আমি খুব দুশ্চিন্তায় আছি, কী হবে জানি না", "worried"),
    ("আজ আমি শান্তিতে একটু ভালো আছি", "calm"),
    ("THIS IS UNACCEPTABLE, I am angry!!!", "angry"),
    ("finally it works, I am so happy!", "happy"),
])
def test_text_detection(text, expected):
    assert analyze_text(text).primary == expected


def test_plain_command_is_neutral_no_signal():
    reading = analyze_text("নোটপ্যাড খোলো")
    assert reading.primary == "neutral"
    assert reading.signals == []


def test_bank_words_join_without_punctuation():
    # regression pin: the punct regex must not eat the Bangla block
    reading = analyze_text("আজকে আমার মনটা ভালো নেই")
    assert reading.scores["sad"] > 0
    assert "মনটা ভালো নেই" in reading.signals


# ── confidence gate: no steering on thin evidence ──────────────────────────

def test_neutral_turn_gets_no_hint():
    engine = EmotionEngine()
    turn = engine.analyze_turn("নোটপ্যাড খোলো", session_id="s")
    assert turn.decision is None
    assert turn.hint is None
    assert turn.delivery == ""


def test_weak_or_mixed_signal_gets_no_hint():
    engine = EmotionEngine()
    # mixed evidence: calm and worried markers cancel into low confidence
    turn = engine.analyze_turn("আজ ভালো আছি, কিন্তু একটু চিন্তায় আছি", session_id="s")
    assert turn.fused.confidence < 0.50
    assert turn.hint is None
    # and the empathy gate itself refuses anything under 0.50
    from myagent.emotion.context_analyzer import ContextFlags
    from myagent.emotion.emotion_fusion import FusedEmotion
    from myagent.emotion.empathy_engine import decide
    weak = FusedEmotion(scores={"sad": 1.0}, primary="sad", confidence=0.40)
    assert decide(weak, ContextFlags()) is None


def test_strong_signal_gets_hint_that_never_announces_emotion():
    engine = EmotionEngine()
    turn = engine.analyze_turn("আজকে আমার মনটা ভালো নেই", session_id="s")
    assert turn.decision is not None
    assert turn.decision.strategy == "comfort"
    assert "Do not name or announce" in turn.hint
    assert "signal, not a certainty" in turn.hint
    assert turn.delivery.startswith("Voice delivery:")


# ── context trends ─────────────────────────────────────────────────────────

def test_repeated_frustration_detected_and_guidance_flags_it():
    engine = EmotionEngine()
    turn = engine.analyze_turn(
        "এটা আবার সেই একই সমস্যা, বারবার কাজ করছে না",
        history_texts=["কতবার বললাম এটা কাজ করছে না"],
        session_id="s")
    assert turn.fused.primary == "frustrated"
    assert "repeated-frustration" in turn.fused.signals
    assert "come up several times" in turn.decision.guidance


def test_context_alone_does_not_create_emotion_from_neutral_words():
    neutral = analyze_text("নোটপ্যাড খোলো")
    ctx = analyze_context(
        ["কতবার বললাম এটা কাজ করছে না", "আবার সেই একই সমস্যা কাজ করছে না"],
        neutral)
    # the trend flags exist (the history IS frustrated)...
    assert ctx.prior_primary == "frustrated"
    fused = fuse(neutral, ctx)
    # context boosts exist, but the primary must stay neutral: the words of
    # THIS turn carry no feeling, so there is nothing to steer.
    assert fused.primary == "neutral"


def test_sustained_low_mood_adds_gentle_guidance():
    engine = EmotionEngine()
    turn = engine.analyze_turn(
        "আজকেও মনটা ভালো নেই",
        history_texts=["আজ আমার মনটা ভালো নেই", "একদম ভালো লাগছে না"],
        session_id="s")
    assert turn.decision is not None
    assert "extra gentle" in turn.decision.guidance


# ── voice: arousal re-weights, never invents ───────────────────────────────

def test_voice_features_map_to_arousal():
    loud = analyze_voice_features({"energy": 0.5, "variation": 0.3, "rate": 16.0})
    quiet = analyze_voice_features({"energy": 0.05, "variation": 0.01, "rate": 4.0})
    assert loud.arousal is not None and quiet.arousal is not None
    assert loud.arousal > quiet.arousal


def test_voice_without_signal_is_none():
    assert analyze_voice_features({}).arousal is None
    assert analyze_voice_features({"energy": "loud"}).arousal is None


def test_loud_voice_alone_never_invents_anger():
    engine = EmotionEngine()
    turn = engine.analyze_turn(
        "নোটপ্যাড খোলো", session_id="s",
        voice_features={"energy": 0.5, "variation": 0.3, "rate": 16.0})
    assert turn.fused.primary == "neutral"
    assert turn.decision is None
    assert turn.snapshot.source == "voice"


def test_voice_arousal_reweights_existing_candidate():
    engine = EmotionEngine()
    calm_turn = engine.analyze_turn("আজ আমার রেজাল্ট অনেক ভালো হয়েছে", session_id="s")
    hot_turn = engine.analyze_turn(
        "আজ আমার রেজাল্ট অনেক ভালো হয়েছে", session_id="s",
        voice_features={"energy": 0.45, "variation": 0.2, "rate": 14.0})
    assert hot_turn.fused.primary == "happy"
    assert hot_turn.fused.confidence != calm_turn.fused.confidence


# ── state: in-memory, bounded, clearable ───────────────────────────────────

def test_state_is_bounded_and_evicts_oldest_session():
    engine = EmotionEngine(max_sessions=2)
    for i in range(5):
        engine.analyze_turn("আজকে আমার মনটা ভালো নেই", session_id=f"s{i}")
    assert engine.current("s0") is None          # evicted
    assert engine.current("s4") is not None
    engine.clear("s4")
    assert engine.current("s4") is None
    assert engine.state_view("s4") is None


def test_state_view_shape_for_voice_steering():
    engine = EmotionEngine()
    engine.analyze_turn("আজকে আমার মনটা ভালো নেই", session_id="voice")
    view = engine.state_view("voice")
    assert view["primary"] == "sad"
    assert view["strategy"] == "comfort"
    assert view["delivery"]
    assert view["hint"]


# ── settings: default on, toggle persists as the ONLY row ──────────────────

def test_emotion_prefs_default_on_and_roundtrip(tmp_path):
    from myagent.storage.db import Store, Vault
    store = Store(tmp_path / "m.db", vault=Vault(b"e" * 32))
    assert load_emotion_prefs(store) == {"enabled": True}
    assert save_emotion_prefs(store, {"enabled": False}) == {"enabled": False}
    assert load_emotion_prefs(store) == {"enabled": False}
    # garbage input sanitizes back to the default
    assert save_emotion_prefs(store, {"enabled": "yes"}) == {"enabled": True}
    rows = store.conn.execute(
        "SELECT key FROM settings WHERE key LIKE '%emotion%'").fetchall()
    assert [r[0] for r in rows] == ["emotion_prefs"]


# ── planner wiring: hint after Soul, under the preamble ────────────────────

def test_hint_lands_after_soul_in_build_messages():
    from myagent.providers.router import SECURITY_PREAMBLE, build_messages
    msgs = build_messages("anything", tools=[], soul="SOUL-MARKER",
                          emotion_hint="HINT-MARKER")
    sys_text = msgs[0].content
    assert sys_text.startswith(SECURITY_PREAMBLE)
    assert sys_text.index("SOUL-MARKER") < sys_text.index("HINT-MARKER")


def test_no_hint_no_block():
    from myagent.providers.router import build_messages
    msgs = build_messages("anything", tools=[], soul="SOUL-MARKER")
    assert "Emotion awareness" not in msgs[0].content


# ── runtime surface: toggle gates chat hint AND voice hook ─────────────────

def _runtime(tmp_path):
    from myagent.memory.manager import MemoryManager
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    rt = Runtime.__new__(Runtime)
    rt.store = Store(tmp_path / "m.db", vault=Vault(b"e" * 32))
    rt.memory_manager = MemoryManager(rt.store)
    return rt


def test_runtime_actions_and_toggle_gate(tmp_path):
    rt = _runtime(tmp_path)
    # default ON
    assert rt.handle_memory_manage({"action": "emotion_prefs"})["prefs"] == {"enabled": True}
    assert rt.handle_memory_manage({"action": "emotion_state"}) == {"state": None}

    voice = rt.handle_memory_manage({
        "action": "emotion_voice", "text": "আজকে আমার মনটা ভালো নেই",
        "energy": 0.1, "variation": 0.02, "rate": 5.0})
    assert voice["state"]["primary"] == "sad"
    assert voice["state"]["source"] == "voice"

    state = rt.handle_memory_manage({"action": "emotion_state", "query": "voice"})
    assert state["state"]["primary"] == "sad"

    # turn OFF — everything stops
    rt.handle_memory_manage({"action": "emotion_prefs", "automatic": False})
    assert rt.handle_memory_manage({
        "action": "emotion_voice", "text": "আজকে আমার মনটা ভালো নেই"}) == {"state": None}
    hint, small = rt._emotion_hint_for("কতবার বললাম এটা কাজ করছে না", None, "s1")
    assert hint is None and small is None

    # turn back ON — chat hint flows again
    rt.handle_memory_manage({"action": "emotion_prefs", "automatic": True})
    hint, small = rt._emotion_hint_for("কতবার বললাম এটা কাজ করছে না", None, "s1")
    assert hint and "frustrated" in hint
    assert small == {"primary": "frustrated", "confidence": small["confidence"]}


def test_runtime_voice_requires_text(tmp_path):
    rt = _runtime(tmp_path)
    with pytest.raises(Exception):
        rt.handle_memory_manage({"action": "emotion_voice", "text": "  "})
