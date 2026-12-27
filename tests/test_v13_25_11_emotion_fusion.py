"""v13.25.11 — audio+text emotion fusion contract (spec §3C/§3D/§3E).

The shell correlates measured PCM aggregates to transcripts (FIFO over
completed segments, labeled inferred_order) and sends features + meta.
This file pins the Python half:

- matched audio participates (audio_available, arousal band, evidence);
- text-only fallback is explicit (audio keys absent, never zero-filled);
- audio arousal RE-WEIGHTS text candidates only — it can never invent an
  emotion from neutral words (loud != angry), and never flips a confident
  text reading (conflict stays visible in evidence);
- invalid PCM aggregates (NaN/inf/strings) are unavailable, not crashes;
- pitch/prosody stay unavailable (no pitch tracker exists in AURA);
- response adaptation strategies exist for the spec's emotions.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion import EmotionEngine  # noqa: E402
from myagent.emotion.voice_emotion import analyze_voice_features  # noqa: E402

MATCHED = {"energy": 0.62, "variation": 0.18, "rate": 9.0, "peak": 0.8,
           "silence_s": 0.4, "correlation_status": "matched_inferred_order",
           "utterance_id": 7, "audio_segment_id": 7, "transcript_event_id": 3}
SAD_BN = "আজকে আমার মনটা ভালো নেই একদম"


def _view(engine, text, features=None, sid="voice"):
    return engine.analyze_turn(text, session_id=sid, voice_features=features).state_view()


def test_matched_audio_participates_with_evidence():
    v = _view(EmotionEngine(), SAD_BN, MATCHED)
    assert v["audio_available"] is True
    assert v["correlation_status"] == "matched_inferred_order"
    assert v["utterance_id"] == 7 and v["transcript_event_id"] == 3
    assert v["text_emotion"] == "sad" and v["final_emotion"] == "sad"
    assert v["audio_emotion"] == "activated"          # arousal BAND, not a word
    assert v["evidence"]["voice_used"] == ["energy", "variation", "rate", "peak", "silence_s"]
    assert v["evidence"]["voice_arousal"] is not None
    fa = v["features_available"]
    assert fa["energy"] and fa["variation"] and fa["rate"] and fa["peak"] and fa["silence"]
    assert fa["pitch"] is False and fa["prosody"] is False   # never measured


def test_text_only_fallback_is_explicit_never_zero_audio():
    v = _view(EmotionEngine(), SAD_BN,
              {"correlation_status": "text_only_no_audio", "transcript_event_id": 4})
    assert v["audio_available"] is False
    assert v["audio_emotion"] is None
    assert v["correlation_status"] == "text_only_no_audio"
    assert v["final_emotion"] == "sad"                       # text still reads right
    assert v["features_available"]["energy"] is False
    assert v["evidence"]["voice_used"] == []


def test_no_features_at_all_is_text_only():
    v = _view(EmotionEngine(), SAD_BN, None)
    assert v["audio_available"] is False and v["audio_emotion"] is None
    assert v["correlation_status"] is None and v["final_emotion"] == "sad"


def test_conflicting_audio_and_text_stays_visible_text_wins():
    # happy words spoken flat/calm: band says calm, text says happy, final happy
    v = _view(EmotionEngine(), "আজকে আমার খুব ভালো লাগছে",
              {"energy": 0.05, "variation": 0.01, "rate": 2.0,
               "correlation_status": "matched_inferred_order", "utterance_id": 9})
    assert v["text_emotion"] == "happy"
    assert v["audio_emotion"] == "calm"
    assert v["final_emotion"] == "happy"


def test_loud_audio_cannot_invent_emotion_from_neutral_words():
    v = _view(EmotionEngine(), "Please open the settings page",
              {"energy": 0.9, "variation": 0.4, "rate": 20.0})
    assert v["final_emotion"] == "neutral"                   # no over-classification
    assert v["uncertain"] is True
    assert v["audio_emotion"] == "activated"                 # but honestly reported


def test_invalid_pcm_aggregates_are_unavailable_not_crashes():
    for bad in ({"energy": float("nan"), "variation": "loud", "rate": float("inf")},
                {"energy": None, "variation": [], "rate": {}},
                {"energy": -3, "variation": -1, "rate": -2}):
        ve = analyze_voice_features(bad)
        assert ve.arousal is None
    assert analyze_voice_features(None).arousal is None
    assert analyze_voice_features({}).arousal is None
    v = _view(EmotionEngine(), SAD_BN,
              {"energy": float("nan"), "correlation_status": "matched_inferred_order"})
    assert v["audio_available"] is False                     # NaN never becomes audio


def test_silent_segment_features_do_not_create_arousal():
    ve = analyze_voice_features({"energy": 0.0, "variation": 0.0, "rate": 0.0, "peak": 0.0})
    assert ve.arousal is None


def test_supported_categories_and_response_strategies():
    cases = [
        ("আজকে আমার খুব ভালো লাগছে", "happy", "celebrate"),
        (SAD_BN, "sad", "comfort"),
        ("You make me so angry, this is unacceptable", "angry", "deescalate"),
        ("I'm so frustrated, nothing works today", "frustrated", "deescalate"),
        ("I feel calm and relaxed today", "calm", "steady"),
        ("This is amazing, I'm so excited!", "excited", "mirror"),
        ("I don't understand this at all, it's confusing", "confused", "clarify"),
        ("Please open the settings page", "neutral", None),
    ]
    eng = EmotionEngine()
    for text, primary, strategy in cases:
        v = _view(eng, text, None, sid="cat")
        assert v["text_emotion"] == primary, (text, v)
        assert v["strategy"] == strategy, (text, v)
        if strategy:  # adaptation actually reaches the conversation
            assert v["hint"] or v["delivery"]


def test_mixed_bangla_english_text_only_still_reads():
    v = _view(EmotionEngine(), "আজকে I feel really sad and tired",
              {"correlation_status": "text_only_no_audio"})
    assert v["final_emotion"] in ("sad", "worried")
    assert v["audio_available"] is False
