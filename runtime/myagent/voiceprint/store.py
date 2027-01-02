"""Encrypted voiceprint storage (AUTH-02).

Only the speaker-embedding centroid is kept — never raw enrollment
audio. The JSON payload is sealed with the same machine-local Fernet
Vault the memory store uses (storage.db.Vault, key in <AURA_HOME>/db.key),
so a stolen copy of voiceprint.bin alone does not reveal the voiceprint.
Deletion is a hard unlink: there is no trash/recycle for biometrics.
"""
from __future__ import annotations

import json
import pathlib
import time

from ..storage.db import Vault
from .embedder import aura_home


def _path() -> pathlib.Path:
    return aura_home() / "voiceprint.bin"


def load_profile_with_state() -> tuple[dict | None, str]:
    """(profile, state) where state is "ready" | "missing" | "corrupt".

    v13.26.46 audit BUG-01: a voiceprint file that EXISTS but cannot be
    decrypted/parsed is NOT "not enrolled". Collapsing the two made a
    damaged profile silently disarm the speaker gate — anyone's voice
    then streamed freely. Callers must fail closed on "corrupt"."""
    p = _path()
    if not p.is_file():
        return None, "missing"
    try:
        raw = Vault().open_bytes(p.read_bytes())
        profile = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001 — corrupt profile must not crash voice
        return None, "corrupt"
    if not isinstance(profile, dict) or "centroid" not in profile:
        return None, "corrupt"
    return profile, "ready"


def load_profile() -> dict | None:
    profile, _state = load_profile_with_state()
    return profile


def save_profile(centroid: list[float], samples: int) -> dict:
    profile = {
        "centroid": [round(float(x), 6) for x in centroid],
        "dim": len(centroid),
        "samples": int(samples),
        "created": int(time.time()),
        "model": "campplus_sv_zh_en_16k-common_advanced",
    }
    blob = Vault().seal_bytes(json.dumps(profile).encode("utf-8"))
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".bin.part")
    tmp.write_bytes(blob)
    tmp.replace(p)
    return profile


def delete_profile() -> bool:
    p = _path()
    existed = p.exists()
    try:
        p.unlink(missing_ok=True)
    except OSError:
        return False
    return existed
