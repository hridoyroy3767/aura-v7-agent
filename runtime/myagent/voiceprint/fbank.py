"""Kaldi-compatible log-mel fbank for the CAM++ speaker embedder (AUTH-01/02).

Recipe mirrors the one sherpa-onnx (k2-fsa) uses for its CAM++ models —
16 kHz, 80 mel bins, 20 Hz..7600 Hz, 25 ms frames / 10 ms hop, Hamming
window, DC removal, no dithering, no edge snipping, natural-log power
mel energies with Kaldi-style area-normalized triangular filters.
Global-mean CMVN (per-bin mean over frames) is applied by the embedder,
matching sherpa-onnx's `global-mean` feature normalization for CAM++.

This is deliberately numpy-only: torch must never enter the frozen
runtime (the exe stays ~130 MB), and fbank is cheap to compute exactly.
"""
from __future__ import annotations

import numpy as np

SR = 16000
N_MEL = 80
FRAME_LEN = 400          # 25 ms at 16 kHz
HOP = 160                # 10 ms
LOW_F = 20.0
HIGH_F = 7600.0          # Nyquist - 400, the k2/lhotse default convention
N_FFT = 512              # next pow2 >= FRAME_LEN (Kaldi convention)
EPS = 1e-10


def _mel(freq: np.ndarray) -> np.ndarray:
    return 1127.0 * np.log1p(freq / 700.0)


def _inv_mel(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (np.exp(mel / 1127.0) - 1.0)


def mel_filterbank() -> np.ndarray:
    """[80, 257] triangular mel filterbank, Kaldi area normalization."""
    points = _inv_mel(np.linspace(_mel(LOW_F), _mel(HIGH_F), N_MEL + 2))
    bins = np.floor((N_FFT + 1) * points / SR).astype(int)
    fb = np.zeros((N_MEL, N_FFT // 2 + 1), dtype=np.float64)
    for i in range(N_MEL):
        left, center, right = int(bins[i]), int(bins[i + 1]), int(bins[i + 2])
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        for k in range(left, center):
            if 0 <= k < fb.shape[1]:
                fb[i, k] = (k - left) / max(1, center - left)
        for k in range(center, right):
            if 0 <= k < fb.shape[1]:
                fb[i, k] = (right - k) / max(1, right - center)
        width = points[i + 2] - points[i]
        if width > 0:
            fb[i] *= 2.0 / width
    return fb.astype(np.float32)


_FILTERBANK: np.ndarray | None = None
_WINDOW: np.ndarray | None = None


def log_mel(wave: np.ndarray) -> np.ndarray:
    """float32 mono 16 kHz in [-1, 1] -> [T, 80] log-mel features."""
    global _FILTERBANK, _WINDOW
    x = np.asarray(wave, dtype=np.float32).reshape(-1)
    if x.size == 0:
        return np.zeros((0, N_MEL), dtype=np.float32)
    x = x - float(x.mean())                       # remove_dc_offset
    if _WINDOW is None:
        _WINDOW = np.hamming(FRAME_LEN).astype(np.float32)
    if _FILTERBANK is None:
        _FILTERBANK = mel_filterbank()
    pad = FRAME_LEN // 2                          # snip_edges=False framing
    xp = np.pad(x, pad, mode="constant")
    n_frames = 1 + (xp.size - FRAME_LEN) // HOP
    idx = np.arange(FRAME_LEN)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = xp[idx] * _WINDOW
    power = np.fft.rfft(frames, n=N_FFT, axis=1)
    power = power.real ** 2 + power.imag ** 2
    mel = power @ _FILTERBANK.T
    return np.log(np.maximum(mel, EPS)).astype(np.float32)
