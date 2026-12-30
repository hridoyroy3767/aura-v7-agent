"""CAM++ speaker embedding via ONNX Runtime — fully on-device (AUTH-01/02).

The model (3D-Speaker CAM++, 192-dim embeddings) is downloaded ONCE from
the k2-fsa sherpa-onnx GitHub release into <AURA_HOME>/models/ at first
enrollment; after that, verification runs 100% locally — no audio ever
leaves the PC for speaker checks. onnxruntime is imported lazily so a
missing provider degrades to VerifierUnavailable (fail-closed in the
service) instead of breaking the whole runtime.
"""
from __future__ import annotations

import hashlib
import logging
import os
import pathlib
import threading

import numpy as np

from .fbank import log_mel

log = logging.getLogger("aura.voiceprint")

MODEL_FILENAME = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/" + MODEL_FILENAME
)
MODEL_SIZE = 28_281_165
# SHA-256 of the release asset itself, read from the GitHub API `digest`
# field for this exact asset (v13.26.44) — a downloaded file that fails
# this is not the model, whatever it weighs.
MODEL_SHA256 = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"


def _file_sha256(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class VerifierUnavailable(RuntimeError):
    """Raised when no embedding can be produced (no model / no runtime).

    The service maps this to verdict "unavailable" — fail-closed: when
    enrolled, audio is NOT forwarded on an unverifiable guess.
    """


def aura_home() -> pathlib.Path:
    env = os.environ.get("AURA_HOME", "")
    return pathlib.Path(env) if env else pathlib.Path.home() / ".aura"


def model_path() -> pathlib.Path:
    override = os.environ.get("AURA_VOICE_MODEL", "")
    if override:
        return pathlib.Path(override)
    return aura_home() / "models" / MODEL_FILENAME


def model_ready() -> bool:
    p = model_path()
    try:
        # A test override may be any size; the real download must be EXACTLY
        # the release asset's size (v13.26.44 — was a loose >= half, which
        # let a truncated download count as ready).
        if os.environ.get("AURA_VOICE_MODEL"):
            return p.is_file() and p.stat().st_size >= 1
        return p.is_file() and p.stat().st_size == MODEL_SIZE
    except OSError:
        return False


_download_lock = threading.Lock()
_downloading = False


def model_downloading() -> bool:
    return _downloading


def _download_worker() -> None:
    global _downloading
    import shutil
    import urllib.request

    dest = model_path()
    tmp = dest.with_suffix(".onnx.part")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            MODEL_URL,
            headers={"User-Agent": "AURA-Desktop voice-model download (sherpa-onnx CAM++)"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh, length=1 << 20)
        size = tmp.stat().st_size
        if size != MODEL_SIZE:
            tmp.unlink(missing_ok=True)
            log.error("voiceprint model download wrong size (%s bytes, expected %s) — discarded",
                      size, MODEL_SIZE)
            return
        if _file_sha256(tmp) != MODEL_SHA256:
            tmp.unlink(missing_ok=True)
            log.error("voiceprint model download failed its SHA-256 integrity check — discarded")
            return
        # Prove it loads before it becomes the live model.
        import onnxruntime as ort

        ort.InferenceSession(str(tmp), providers=["CPUExecutionProvider"])
        tmp.replace(dest)
        log.info("voiceprint model ready: %s (%s bytes)", dest, size)
    except Exception as exc:  # noqa: BLE001 — surfaced via profile status/log
        log.error("voiceprint model download failed: %s", exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    finally:
        with _download_lock:
            _downloading = False


def ensure_model_async() -> bool:
    """Start the one-time model download if needed. True if ready/started."""
    global _downloading
    if model_ready():
        return True
    with _download_lock:
        if _downloading:
            return True
        _downloading = True
    threading.Thread(target=_download_worker, name="aura-voice-model-dl", daemon=True).start()
    log.info("voiceprint model download started -> %s", model_path())
    return True


class Embedder:
    """Lazily-loaded ONNX CAM++ session. One instance per process."""

    def __init__(self, path: pathlib.Path | None = None):
        self._path = path or model_path()
        self._session = None
        self._input_name = ""

    def _ensure(self) -> None:
        if self._session is not None:
            return
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise VerifierUnavailable(f"onnxruntime is not available: {exc}") from exc
        if not self._path.is_file():
            raise VerifierUnavailable(f"speaker model not downloaded yet: {self._path}")
        # v13.26.44: the live model file must match the pinned digest
        # (skipped for an explicit test override / explicit path).
        if not os.environ.get("AURA_VOICE_MODEL") and self._path == model_path():
            try:
                digest = _file_sha256(self._path)
            except OSError as exc:
                raise VerifierUnavailable(f"speaker model could not be read: {exc}") from exc
            if digest != MODEL_SHA256:
                self._path.unlink(missing_ok=True)
                raise VerifierUnavailable(
                    "speaker model failed its integrity check and was deleted — "
                    "enroll again to re-download it")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(self._path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self._input_name = self._session.get_inputs()[0].name

    def embed(self, wave_f32: np.ndarray) -> np.ndarray:
        """16 kHz float32 mono in [-1,1] -> L2-normalized embedding [192]."""
        self._ensure()
        feats = log_mel(wave_f32)
        if feats.shape[0] == 0:
            raise VerifierUnavailable("empty audio")
        feats = feats - feats.mean(axis=0, keepdims=True)   # global-mean CMVN
        out = self._session.run(
            None, {self._input_name: feats[None].astype(np.float32)}
        )[0]
        vec = np.asarray(out, dtype=np.float64).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm <= 0 or not np.isfinite(norm):
            raise VerifierUnavailable("model produced an empty embedding")
        return vec / norm


_default: Embedder | None = None


def get_embedder() -> Embedder:
    global _default
    if _default is None:
        _default = Embedder()
    return _default
