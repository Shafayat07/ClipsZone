"""Synthesised, copyright-free sound effects (whoosh transition, bass boom)."""
from __future__ import annotations

import wave

import numpy as np

from . import config

SR = 44100


def _write(path, x: np.ndarray) -> None:
    x = np.clip(x / (np.abs(x).max() + 1e-9) * 0.9, -1, 1)
    data = (np.stack([x, x], axis=1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(data.tobytes())


def whoosh(dur: float = 0.55) -> np.ndarray:
    n = int(SR * dur)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n)
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    # band-pass sweep approximated by shaping the spectrum around a moving centre
    out = np.zeros(n)
    steps = 12
    for k in range(steps):
        c = 300 * (12 ** (k / (steps - 1)))
        band = np.exp(-0.5 * ((freqs - c) / (c * 0.5)) ** 2)
        seg = np.fft.irfft(spec * band, n)
        win = np.zeros(n)
        a, b = int(n * k / steps), int(n * (k + 1) / steps)
        win[a:b] = 1
        out += seg * np.convolve(win, np.hanning(n // 6) / (n // 12), mode="same")
    env = np.sin(np.linspace(0, np.pi, n)) ** 1.5
    return out * env


def boom(dur: float = 1.1) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 4) + 38
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) * np.exp(-t * 3.2)
    click = np.random.default_rng(3).standard_normal(n) * np.exp(-t * 90) * 0.5
    x = body + click
    return np.tanh(x * 2.2)


def ensure_sfx() -> dict[str, str]:
    paths = {"whoosh": config.SFX_DIR / "whoosh.wav", "boom": config.SFX_DIR / "boom.wav"}
    if not paths["whoosh"].exists():
        _write(paths["whoosh"], whoosh())
    if not paths["boom"].exists():
        _write(paths["boom"], boom())
    return {k: str(v) for k, v in paths.items()}
