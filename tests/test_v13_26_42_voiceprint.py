"""v13.26.42 AUTH-01/02 — owner speaker verification, sandbox-proven parts:

- fbank recipe shapes/determinism (440 Hz sine peaks in the right mel bin);
- the ONNX embedder runs end-to-end against a tiny deterministic fixture
  graph (tests/fixtures/fake_campplus.onnx) — real-model accuracy on the
  owner's voice is HP calibration, logged via verify scores;
- service verdict bands with a stub embedder (owner/grey/unknown,
  fail-closed "unavailable", "not_enrolled" passthrough);
- encrypted store roundtrip + hard delete under a temp AURA_HOME;
- source pins for the TS wiring (shim route, bridge routes, hook gate,
  VoiceEngine caption, Settings enrollment UI).

Sandbox honesty: no real voice audio exists here; same-speaker vs
different-speaker separation is proven on HP during enrollment testing.
"""
from __future__ import annotations

import base64
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "fake_campplus.onnx"


def _sine_pcm_b64(freq: float = 440.0, seconds: float = 2.0) -> str:
    t = np.arange(int(16000 * seconds), dtype=np.float32) / 16000.0
    wave = (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    pcm = (wave * 32767).astype(np.int16)
    return base64.b64encode(pcm.tobytes()).decode()


def _sine_wave(freq: float = 440.0, seconds: float = 1.0) -> np.ndarray:
    t = np.arange(int(16000 * seconds), dtype=np.float32) / 16000.0
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


# ---------------- fbank ----------------

def test_fbank_shape_and_sine_peak_bin():
    from myagent.voiceprint.fbank import log_mel

    feats = log_mel(_sine_wave(440.0, 1.0))
    assert feats.ndim == 2 and feats.shape[1] == 80
    assert feats.shape[0] >= 90                      # ~1s at 10ms hop
    assert np.isfinite(feats).all()
    peak_bin = int(np.argmax(feats.mean(axis=0)))
    assert 10 <= peak_bin <= 22, peak_bin            # 440 Hz region


def test_fbank_silence_is_finite():
    from myagent.voiceprint.fbank import log_mel

    feats = log_mel(np.zeros(16000, dtype=np.float32))
    assert np.isfinite(feats).all()


# ---------------- embedder (fixture ONNX) ----------------

def test_embedder_fixture_graph_end_to_end():
    from myagent.voiceprint.embedder import Embedder

    emb = Embedder(path=FIXTURE)
    v1 = emb.embed(_sine_wave(440.0, 1.0))
    v2 = emb.embed(_sine_wave(440.0, 1.0))
    assert v1.shape == (192,)
    assert abs(float(np.linalg.norm(v1)) - 1.0) < 1e-5
    assert np.allclose(v1, v2)                       # deterministic


# ---------------- service verdict bands (stub embedder) ----------------

class _StubEmbedder:
    def __init__(self, vec=None, fail=False):
        self._vec = vec
        self._fail = fail

    def embed(self, wave):
        if self._fail:
            from myagent.voiceprint.embedder import VerifierUnavailable

            raise VerifierUnavailable("stub: model missing")
        return np.asarray(self._vec, dtype=np.float64)


def _unit(index: int, dim: int = 192) -> np.ndarray:
    v = np.zeros(dim)
    v[index] = 1.0
    return v


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_HOME", str(tmp_path))
    monkeypatch.setenv("AURA_VOICE_MODEL", str(FIXTURE))   # model_ready() True
    return tmp_path


def test_verify_without_enrollment_is_not_enrolled(home):
    from myagent.voiceprint import service

    out = service.verify(_sine_pcm_b64(), embedder=_StubEmbedder(_unit(0)))
    assert out["verdict"] == "not_enrolled"


def test_enroll_then_owner_unknown_grey_bands(home):
    from myagent.voiceprint import service

    sample = _sine_pcm_b64()
    enrolled = service.enroll([sample, sample], embedder=_StubEmbedder(_unit(0)))
    assert enrolled["ok"] is True and enrolled["samples"] == 2

    owner = service.verify(sample, embedder=_StubEmbedder(_unit(0)))
    assert owner["verdict"] == "owner" and owner["score"] > 0.99

    unknown = service.verify(sample, embedder=_StubEmbedder(_unit(1)))
    assert unknown["verdict"] == "unknown" and unknown["score"] < 0.42

    # cosine 0.48 with the centroid -> grey band
    grey_vec = 0.48 * _unit(0) + float(np.sqrt(1 - 0.48**2)) * _unit(1)
    grey = service.verify(sample, embedder=_StubEmbedder(grey_vec))
    assert grey["verdict"] == "grey" and 0.42 <= grey["score"] < 0.55


def test_unavailable_embedder_fails_closed(home):
    from myagent.voiceprint import service

    sample = _sine_pcm_b64()
    assert service.enroll([sample], embedder=_StubEmbedder(_unit(0)))["ok"] is True
    out = service.verify(sample, embedder=_StubEmbedder(fail=True))
    assert out["verdict"] == "unavailable" and out["score"] is None


def test_enroll_rejects_short_samples(home):
    from myagent.voiceprint import service

    out = service.enroll([_sine_pcm_b64(seconds=0.3)], embedder=_StubEmbedder(_unit(0)))
    assert out["ok"] is False and out["error"] == "SAMPLE_TOO_SHORT"


def test_profile_status_and_hard_delete(home):
    from myagent.voiceprint import service, store

    assert service.profile_status()["enrolled"] is False
    service.enroll([_sine_pcm_b64()], embedder=_StubEmbedder(_unit(3)))
    status = service.profile_status()
    assert status["enrolled"] is True and status["samples"] == 1
    # encrypted at rest: the file is a Vault blob, not JSON plaintext
    blob = (home / "voiceprint.bin").read_bytes()
    assert b"centroid" not in blob
    assert store.load_profile() is not None
    deleted = service.delete_profile()
    assert deleted["deleted"] is True and deleted["enrolled"] is False
    assert store.load_profile() is None


# ---------------- TS wiring pins ----------------

def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_ts_gate_wiring_pins():
    shim = _read("apps/desktop/src/gen1/lib/shim.ts")
    assert "p.startsWith('/v1/voiceprint/')" in shim
    assert "bridgeCall(m, '/voice" in shim or "bridgeCall('POST', '/voice/profile'" in shim

    backend = _read("apps/desktop/src/bridge/backend.ts")
    assert "path === '/voice/enroll'" in backend
    assert "path === '/voice/verify'" in backend
    assert "path === '/voice/profile'" in backend
    assert "'VoiceEnroll'" in backend and "'VoiceVerify'" in backend

    hook = _read("apps/desktop/src/features/voice/use-live-voice.ts")
    assert "verifyUtterance" in hook
    assert "speakerGate" in hook
    assert "app.speaker" in hook

    engine = _read("apps/desktop/src/bridge/VoiceEngine.tsx")
    assert "app.speaker" in engine
    assert "verifyUtterance" in engine

    settings = _read("apps/desktop/src/gen1/pages/settings.tsx")
    assert "Voice Authentication" in settings
    assert "voiceprint/enroll" in settings
