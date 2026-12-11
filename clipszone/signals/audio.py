"""Audio energy: screaming, laughing, hype = sudden loudness above the local norm."""
from __future__ import annotations

import pathlib
import subprocess

import numpy as np

SR = 16000


def load_audio(path: pathlib.Path) -> np.ndarray:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
           "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def audio_features(samples: np.ndarray) -> dict[str, np.ndarray]:
    """Per-second loudness (dB), excitement, and spectral flux (sudden sound changes)."""
    n = len(samples) // SR
    if n == 0:
        return {"loud": np.zeros(0), "excite": np.zeros(0), "flux": np.zeros(0)}
    frames = samples[: n * SR].reshape(n, SR)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-10)
    db = 20 * np.log10(rms + 1e-6)

    # Excitement: how much louder than the surrounding 60s (median), positive only.
    pad = 30
    padded = np.pad(db, pad, mode="edge")
    med = np.array([np.median(padded[i:i + 2 * pad]) for i in range(n)])
    excite = np.clip(db - med, 0, None)

    # Peak-to-RMS within each second: laughter / shouting is bursty.
    peak = np.abs(frames).max(axis=1)
    burst = np.clip(20 * np.log10((peak + 1e-6) / (rms + 1e-6)) - 10, 0, None)

    # Spectral flux on 4 sub-blocks per second (cheap onset/novelty measure)
    sub = frames.reshape(n, 4, SR // 4)
    spec = np.abs(np.fft.rfft(sub * np.hanning(SR // 4), axis=2))[:, :, :2000]
    spec = np.log1p(spec)
    flat = spec.reshape(n * 4, -1)
    diff = np.clip(np.diff(flat, axis=0, prepend=flat[:1]), 0, None).sum(axis=1)
    flux = diff.reshape(n, 4).mean(axis=1)

    silence = db < (np.percentile(db, 10) + 3)
    return {"loud": db, "excite": excite + 0.3 * burst, "flux": flux, "silence": silence}
