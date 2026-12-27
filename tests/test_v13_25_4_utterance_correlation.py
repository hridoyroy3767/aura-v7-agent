"""v13.25.4 — emotion-side correlation contract (Python half).

Correlation itself lives in the shell (shim.ts): since v13.25.11 the
oldest unconsumed COMPLETED segment FIFO-matches each final (labeled
matched_inferred_order — transcripts carry no utterance ID, so identity is
order-inferred, never proven); with no plausible owner the payload is
text-only (NO energy/variation/rate keys). This file pins the Python half:

- omitted features == unavailable (voice arousal None), NEVER read as
  zero-energy evidence;
- explicit zero features behave identically (no signal either way);
- text-only analysis stays correct for Bangla / English / mixed lines
  (prompt §6 Test 14) — missing audio must not break or invert it;
- pitch/prosody remain unavailable in state_view, matched or not.

The TS-side scenarios (out-of-order, duplicate, ambiguity, expiry) are in
apps/desktop/src/gen1/lib/v13-25-4-utterance-correlation.test.ts.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion import EmotionEngine  # noqa: E402
from myagent.emotion.voice_emotion import analyze_voice_features  # noqa: E402


def test_omitted_features_are_unavailable_not_zero_evidence():
    absent = analyze_voice_features({})
    zeros = analyze_voice_features({"energy": 0.0, "variation": 0.0, "rate": 0.0})
    assert absent.arousal is None and absent.used == []
    assert zeros.arousal is None and zeros.used == []


def test_text_only_bangla_english_mixed_still_classify():
    cases = {
        "আমার মনটা ভালো নেই।": "sad",
        "আজকে আমার খুব ভালো লাগছে।": "happy",
        "I'm feeling frustrated today.": "frustrated",
        "I am fine.": "neutral",
    }
    for text, expected in cases.items():
        engine = EmotionEngine()
        engine.analyze_turn(text, session_id="voice")   # no voice features at all
        view = engine.state_view("voice")
        assert view["primary"] == expected, (text, view)
        # v13.25.11: peak/silence joined the availability map (still all
        # honestly False for a text-only turn; pitch/prosody never measured).
        assert view["features_available"] == {
            "energy": False, "variation": False, "rate": False,
            "peak": False, "silence": False,
            "pitch": False, "prosody": False,
        }


def test_mixed_tired_line_abstains_rather_than_inventing():
    engine = EmotionEngine()
    engine.analyze_turn("আজকে I feel really tired.", session_id="voice")
    view = engine.state_view("voice")
    # No "tired" class exists in the 9-emotion set; neutral+uncertain is the
    # honest reading. It must never be presented as a confident finding.
    assert view["primary"] == "neutral"
    assert view["uncertain"] is True
    assert view["hint"] == ""


def test_zero_features_do_not_change_the_text_reading():
    sad = "আজকে আমার মনটা ভালো নেই"
    plain = EmotionEngine()
    plain.analyze_turn(sad, session_id="voice")
    zeroed = EmotionEngine()
    zeroed.analyze_turn(sad, session_id="voice",
                         voice_features={"energy": 0.0, "variation": 0.0, "rate": 0.0})
    assert zeroed.state_view("voice")["primary"] == plain.state_view("voice")["primary"] == "sad"
    assert zeroed.state_view("voice")["features_available"]["energy"] is False


def test_matched_features_mark_available_but_pitch_stays_unavailable():
    engine = EmotionEngine()
    engine.analyze_turn("আজকে আমার মনটা ভালো নেই", session_id="voice",
                        voice_features={"energy": 0.12, "variation": 0.03, "rate": 9.0})
    view = engine.state_view("voice")
    assert view["features_available"]["energy"] is True
    assert view["features_available"]["variation"] is True
    assert view["features_available"]["rate"] is True
    assert view["features_available"]["pitch"] is False
    assert view["features_available"]["prosody"] is False
