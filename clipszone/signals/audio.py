"""Audio energy: screaming, laughing, hype = sudden loudness above the local norm.

Audio is streamed from ffmpeg in chunks, so a 12-hour stream needs only a few MB of RAM.
"""
from __future__ import annotations

import pathlib
import subprocess

import numpy as np

SR = 16000
CHUNK_SECONDS = 60


def _per_second(frames: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """rms, peak and spectral flux for an (n, SR) block of 1-second frames."""
    n = frames.shape[0]
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-10)
    peak = np.abs(frames).max(axis=1)
    sub = frames.reshape(n, 4, SR // 4)
    spec = np.log1p(np.abs(np.fft.rfft(sub * np.hanning(SR // 4), axis=2))[:, :, :2000])
    flat = spec.reshape(n * 4, -1)
    diff = np.clip(np.diff(flat, axis=0, prepend=flat[:1]), 0, None).sum(axis=1)
    return rms, peak, diff.reshape(n, 4).mean(axis=1)


def analyse_file(path: pathlib.Path) -> dict[str, np.ndarray]:
    """Stream the audio track and return per-second features (see audio_features)."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
           "-ar", str(SR), "-f", "s16le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    rms, peak, flux = [], [], []
    block = SR * 2 * CHUNK_SECONDS
    leftover = b""
    try:
        while True:
            data = proc.stdout.read(block)
            if not data:
                break
            data = leftover + data
            usable = len(data) // (SR * 2) * (SR * 2)
            leftover = data[usable:]
            if usable == 0:
                continue
            x = np.frombuffer(data[:usable], np.int16).astype(np.float32) / 32768.0
            r, p, f = _per_second(x.reshape(-1, SR))
            rms.append(r); peak.append(p); flux.append(f)
    finally:
        proc.stdout.close()
        proc.wait()
    if not rms:
        z = np.zeros(0)
        return {"loud": z, "excite": z, "flux": z, "silence": z.astype(bool)}
    return _finish(np.concatenate(rms), np.concatenate(peak), np.concatenate(flux))


def audio_features(samples: np.ndarray) -> dict[str, np.ndarray]:
    """Same as analyse_file, for samples already in memory (tests, short clips)."""
    n = len(samples) // SR
    if n == 0:
        z = np.zeros(0)
        return {"loud": z, "excite": z, "flux": z, "silence": z.astype(bool)}
    r, p, f = _per_second(samples[: n * SR].reshape(n, SR))
    return _finish(r, p, f)


def _rolling_median(x: np.ndarray, half: int) -> np.ndarray:
    if x.size == 0:
        return x
    padded = np.pad(x, half, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(padded, 2 * half + 1)
    return np.median(win, axis=1)[: x.size]


def _finish(rms: np.ndarray, peak: np.ndarray, flux: np.ndarray) -> dict[str, np.ndarray]:
    db = 20 * np.log10(rms + 1e-6)
    # Excitement: how much louder than the surrounding minute, positive only.
    excite = np.clip(db - _rolling_median(db, 30), 0, None)
    # Peak-to-RMS: laughter / shouting is bursty.
    burst = np.clip(20 * np.log10((peak + 1e-6) / (rms + 1e-6)) - 10, 0, None)
    silence = db < (np.percentile(db, 10) + 3)
    return {"loud": db, "excite": excite + 0.3 * burst, "flux": flux, "silence": silence}


def load_audio(path: pathlib.Path, start: float = 0, dur: float | None = None) -> np.ndarray:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}"]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
