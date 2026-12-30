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


def load_profile() -> dict | None:
    p = _path()
    if not p.is_file():
        return None
    try:
        raw = Vault().open_bytes(p.read_bytes())
        profile = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001 — corrupt profile must not crash voice
        return None
    if not isinstance(profile, dict) or "centroid" not in profile:
        return None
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
