"""v13.25.2 — voice intelligence honesty pins (Python side).

The shell now measures REAL PCM (use-live-voice.ts) and sends per-turn
aggregates (energy/variation from measured RMS levels, rate = transcript
chars/sec). Python-side pins:
- analyze_voice_features reports WHICH features contributed (`used`);
- pitch/prosody are NEVER claimed available (no tracker exists);
- state_view exposes `uncertain` (neutral or sub-gate ⇒ no steering) and
  `features_available` so the UI/runtime never presents a guess as a finding;
- the runtime emotion_voice action passes those fields through.
Hardware truth (real mic/speaker/WebView2) is NOT verified here — that is
the user's Windows PC checklist in STATUS.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

from myagent.emotion import EmotionEngine  # noqa: E402
from myagent.emotion.voice_emotion import analyze_voice_features, features_from_samples  # noqa: E402


def test_used_lists_only_contributing_features():
    full = analyze_voice_features({"energy": 0.3, "variation": 0.1, "rate": 12.0})
    assert full.used == ["energy", "variation", "rate"]
    only_energy = analyze_voice_features({"energy": 0.3})
    assert only_energy.used == ["energy"]
    none = analyze_voice_features({"energy": 0, "variation": 0, "rate": 0})
    assert none.arousal is None and none.used == []


def test_rate_is_transcript_chars_per_second():
    feats = features_from_samples([0.2, 0.4, 0.3], chars=34, seconds=2.0)
    assert feats["rate"] == 17.0
    assert feats["energy"] == round((0.2 + 0.4 + 0.3) / 3, 4)


def test_state_view_marks_neutral_turn_uncertain_without_acoustic_features():
    engine = EmotionEngine()
    engine.analyze_turn("নোটপ্যাড খোলো", session_id="voice")
    view = engine.state_view("voice")
    assert view["uncertain"] is True
    # v13.25.11: peak/silence joined the map (still honestly False here)
    assert view["features_available"] == {
        "energy": False, "variation": False, "rate": False,
        "peak": False, "silence": False,
        "pitch": False, "prosody": False,
    }


def test_state_view_confident_voice_turn_is_not_uncertain_and_pitch_stays_unavailable():
    engine = EmotionEngine()
    turn = engine.analyze_turn(
        "আজকে আমার মনটা ভালো নেই", session_id="voice",
        voice_features={"energy": 0.12, "variation": 0.03, "rate": 9.0})
    view = engine.state_view("voice")
    assert turn.fused.primary == "sad"
    assert view["uncertain"] is False
    assert view["features_available"]["energy"] is True
    assert view["features_available"]["rate"] is True
    # pitch/prosody are never measured anywhere in AURA — always unavailable.
    assert view["features_available"]["pitch"] is False
    assert view["features_available"]["prosody"] is False


def test_runtime_emotion_voice_surfaces_honesty_fields(tmp_path):
    from myagent.memory.manager import MemoryManager
    from myagent.runtime import Runtime
    from myagent.storage.db import Store, Vault
    rt = Runtime.__new__(Runtime)
    rt.store = Store(tmp_path / "m.db", vault=Vault(b"e" * 32))
    rt.memory_manager = MemoryManager(rt.store)
    out = rt.handle_memory_manage({
        "action": "emotion_voice", "text": "আজকে আমার মনটা ভালো নেই",
        "energy": 0.12, "variation": 0.03, "rate": 9.0})
    state = out["state"]
    assert state["primary"] == "sad"
    assert state["uncertain"] is False
    assert state["features_available"]["pitch"] is False
    assert state["features_available"]["energy"] is True
