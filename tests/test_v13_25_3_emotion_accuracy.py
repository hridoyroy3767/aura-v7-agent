"""v13.25.3 — emotion accuracy pins (P1 §5C).

The v13.25.2 probe found two real defects, both fixed here:
1. NEGATION BLINDNESS — "কিছুই ভালো লাগছে না" scored happy 2.0 and a long,
   clearly-sad Bangla utterance was classified happy (0.85). Markers that are
   immediately negated (Bangla postposed না/নেই, English preposed not/no/
   never) are now subtracted, never flipped into the opposite emotion.
2. LEXICON GAPS — "মনটা খারাপ" / "খারাপ লাগছে" (sad) and "boring"/"বোরিং"
   (frustrated) were unhandled, so mixed Bangla-English "খুব boring লাগছে"
   read neutral.

Sarcasm/ambiguous lines must stay NEUTRAL (uncertain) — a lexicon scorer that
confidently misreads sarcasm as joy is worse than one that abstains. Nothing
here claims the user's internal feelings; fusion + the empathy gate still
decide whether any of this steers a reply.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion import EmotionEngine  # noqa: E402
from myagent.emotion.text_emotion import analyze_text  # noqa: E402


def test_negated_positive_does_not_win_the_long_sad_sentence():
    text = ("আজ সারাদিন ধরে মনটা খারাপ লাগছে, কিছুই ভালো লাগছে না, "
            "কাউকে কিছু বলতেও ইচ্ছা করছে না")
    r = analyze_text(text)
    assert r.primary == "sad"
    assert r.scores["happy"] == 0.0
    assert any(s.startswith("neg:") for s in r.signals)   # inspectable, not magic


def test_english_negation_subtracts_without_flipping():
    r = analyze_text("I'm not happy at all")
    assert r.primary == "neutral"          # NOT happy, and NOT forced into sad
    r2 = analyze_text("I am not sad, just waiting")
    assert r2.scores["sad"] == 0.0


def test_bangla_negated_calm_reads_sad_not_calm():
    r = analyze_text("আমি ভালো নেই")
    assert r.primary == "sad"


def test_mixed_bangla_english_boring_is_frustrated_not_neutral():
    r = analyze_text("খুব boring লাগছে")
    assert r.primary == "frustrated"
    assert r.confidence >= 0.5


def test_bangla_core_emotions_still_land():
    assert analyze_text("আজকে আমার মনটা ভালো নেই").primary == "sad"
    assert analyze_text("আমি খুব খুশি আজকে").primary == "happy"
    assert analyze_text("আমার খুব রাগ হচ্ছে").primary == "angry"
    assert analyze_text("ভালো আছি").primary == "calm"
    assert analyze_text("মন খারাপ লাগছে খুব").primary == "sad"


def test_english_core_emotions_still_land():
    assert analyze_text("I feel really sad today").primary == "sad"
    assert analyze_text("I'm so happy right now").primary == "happy"
    assert analyze_text("Open notepad please").primary == "neutral"


def test_commands_are_neutral_in_both_languages():
    assert analyze_text("নোটপ্যাড খোলো").primary == "neutral"
    assert analyze_text("Chrome open করো").primary == "neutral"   # mixed command
    assert analyze_text("I'm fine").primary == "neutral"


def test_sarcasm_and_ambiguity_abstain_instead_of_guessing():
    for text in (
        "Oh great, another Monday. Fantastic.",
        "Yeah, because that went SO well.",
        "বাহ, কী সুন্দর! আবার নষ্ট হলো।",
        "whatever, fine, সব ঠিক আছে",
    ):
        r = analyze_text(text)
        assert r.primary == "neutral", (text, r.primary, r.confidence)


def test_short_utterances():
    assert analyze_text("খুশি").primary == "happy"
    assert analyze_text("sad").primary == "sad"
    assert analyze_text("রাগ হচ্ছে").primary == "angry"


def test_long_english_vent_stays_uncertain_rather_than_forced():
    # No confident label exists in the lexicon for this — neutral is the
    # honest answer (text_emotion has no "tired" class and must not invent one).
    r = analyze_text("I've been waiting three hours and nothing has changed "
                     "and I'm honestly tired of pretending it's okay")
    assert r.primary == "neutral"
    assert r.confidence < 0.5 or r.primary == "neutral"


def test_engine_level_mixed_short_voice_utterance_confident():
    # End-to-end: a short mixed-language voice turn with measured features
    # fuses to a confident, non-uncertain reading.
    engine = EmotionEngine()
    engine.analyze_turn("খুব boring লাগছে", session_id="voice",
                        voice_features={"energy": 0.18, "variation": 0.05, "rate": 7.0})
    view = engine.state_view("voice")
    assert view["primary"] == "frustrated"
    assert view["uncertain"] is False


def test_engine_level_neutral_command_never_steers():
    engine = EmotionEngine()
    engine.analyze_turn("Chrome open করো", session_id="voice",
                        voice_features={"energy": 0.3, "variation": 0.1, "rate": 11.0})
    view = engine.state_view("voice")
    assert view["uncertain"] is True
    assert view["hint"] == ""        # no steering text on an uncertain reading
