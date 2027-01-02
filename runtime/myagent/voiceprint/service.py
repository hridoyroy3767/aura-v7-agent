"""Speaker verification service (AUTH-01/02) — the gate logic.

Semantics (see AUDIO_AUTHENTICATION_PLAN.md):
* no profile enrolled            -> "not_enrolled" (caller streams freely;
                                     the gate only arms after enrollment)
* profile exists but corrupt     -> "profile_unavailable" (FAIL-CLOSED since
                                     v13.26.46 audit BUG-01 — never conflated
                                     with not-enrolled again)
* verifier unavailable           -> "unavailable" (FAIL-CLOSED: the caller
                                     must not forward the audio)
* cosine >= OWNER_THRESHOLD      -> "owner"
* cosine >= GREY_FLOOR           -> "grey" (ask the user to repeat)
* below                          -> "unknown" (another voice — ignore)

Thresholds are initial CAM++ operating points; every score is logged so
the HP field calibration can tighten them with evidence. Enrollment
requires >= MIN_SAMPLE_SECONDS of audio per sample; very short
utterances verify as "grey" (not enough evidence either way).
"""
from __future__ import annotations

import base64
import binascii
import logging

import numpy as np

from . import store
from .embedder import (
    VerifierUnavailable,
    ensure_model_async,
    get_embedder,
    model_downloading,
    model_ready,
)

log = logging.getLogger("aura.voiceprint")

OWNER_THRESHOLD = 0.55
GREY_FLOOR = 0.42
MIN_SAMPLE_SECONDS = 1.2
MIN_VERIFY_SECONDS = 0.6
MAX_SAMPLES = 8
SR = 16000


def _decode_pcm16(audio_b64: str) -> np.ndarray:
    try:
        raw = base64.b64decode(audio_b64, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("audio is not valid base64") from exc
    if len(raw) % 2:
        raw = raw[:-1]
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _embed_or_none(wave: np.ndarray, embedder) -> np.ndarray | None:
    try:
        return embedder.embed(wave)
    except VerifierUnavailable as exc:
        log.warning("speaker verifier unavailable: %s", exc)
        return None


def enroll(samples_b64: list[str], embedder=None) -> dict:
    """Build the voiceprint centroid from enrollment utterances."""
    if not model_ready():
        ensure_model_async()
        return {
            "ok": False,
            "error": "MODEL_DOWNLOADING",
            "message": "Voice model is downloading (~28 MB, internet required). "
                       "Press Enroll again when it finishes.",
            "model_ready": False,
            "model_downloading": True,
        }
    emb = embedder or get_embedder()
    vectors: list[np.ndarray] = []
    for i, s in enumerate(samples_b64[:MAX_SAMPLES]):
        wave = _decode_pcm16(s)
        if wave.size < int(MIN_SAMPLE_SECONDS * SR):
            return {
                "ok": False,
                "error": "SAMPLE_TOO_SHORT",
                "message": f"Sample {i + 1} is too short — read the whole line aloud.",
            }
        vec = _embed_or_none(wave, emb)
        if vec is None:
            return {
                "ok": False,
                "error": "VERIFIER_UNAVAILABLE",
                "message": "The speaker verifier could not run on this machine.",
            }
        vectors.append(vec)
    if not vectors:
        return {"ok": False, "error": "NO_SAMPLES", "message": "No recordings were provided."}
    centroid = np.mean(vectors, axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm <= 0:
        return {"ok": False, "error": "ENROLL_FAILED", "message": "Could not build a voiceprint."}
    centroid = centroid / norm
    profile = store.save_profile(centroid.tolist(), len(vectors))
    log.info("voiceprint enrolled from %s samples", len(vectors))
    return {
        "ok": True,
        "enrolled": True,
        "samples": profile["samples"],
        "created": profile["created"],
        "model_ready": True,
    }


def verify(audio_b64: str, embedder=None) -> dict:
    profile, state = store.load_profile_with_state()
    if state == "missing":
        return {"verdict": "not_enrolled", "score": None}
    if profile is None:
        # v13.26.46 audit BUG-01: the profile EXISTS but is unreadable —
        # fail CLOSED (drop the audio), never "not_enrolled" (which the
        # gate forwards). Re-enrollment overwrites the damaged file.
        log.warning("speaker verify: voiceprint profile corrupt/unreadable — "
                    "failing closed until re-enrollment")
        return {"verdict": "profile_unavailable", "score": None}
    wave = _decode_pcm16(audio_b64)
    if wave.size < int(MIN_VERIFY_SECONDS * SR):
        return {"verdict": "grey", "score": None}
    emb = embedder or get_embedder()
    vec = _embed_or_none(wave, emb)
    if vec is None:
        return {"verdict": "unavailable", "score": None}
    centroid = np.asarray(profile["centroid"], dtype=np.float64)
    cnorm = float(np.linalg.norm(centroid))
    if cnorm <= 0:
        return {"verdict": "unavailable", "score": None}
    score = float(np.dot(vec, centroid / cnorm))
    if score >= OWNER_THRESHOLD:
        verdict = "owner"
    elif score >= GREY_FLOOR:
        verdict = "grey"
    else:
        verdict = "unknown"
    log.info("speaker verify: verdict=%s score=%.3f (owner>=%.2f grey>=%.2f)",
             verdict, score, OWNER_THRESHOLD, GREY_FLOOR)
    return {"verdict": verdict, "score": round(score, 4)}


def profile_status() -> dict:
    profile, state = store.load_profile_with_state()
    return {
        "enrolled": state == "ready",
        # v13.26.46 audit BUG-01: "missing" (never enrolled — gate stays
        # disarmed) vs "corrupt" (enrolled but unreadable — gate must arm
        # and fail closed) are different worlds; surface both.
        "state": state,
        "profile_corrupt": state == "corrupt",
        "samples": profile.get("samples") if profile else None,
        "created": profile.get("created") if profile else None,
        "model_ready": model_ready(),
        "model_downloading": model_downloading(),
    }


def delete_profile() -> dict:
    removed = store.delete_profile()
    log.info("voiceprint deleted (existed=%s)", removed)
    return {"ok": True, "deleted": removed, **profile_status()}
