"""Engagement signals. Every signal is an array on a 1-second grid, scaled 0..1."""
from __future__ import annotations

import numpy as np


def normalize(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    if x.size == 0:
        return x
    lo, hi = np.percentile(x, 5), np.percentile(x, 99.5)
    if hi - lo < 1e-9:
        return np.zeros_like(x)
    return np.clip((x - lo) / (hi - lo), 0, 1)


def smooth(x: np.ndarray, width: int) -> np.ndarray:
    if width <= 1 or x.size == 0:
        return x
    k = np.hanning(width + 2)[1:-1]
    k /= k.sum()
    return np.convolve(x, k, mode="same")


def gaussian_bumps(n: int, times: list[float], weights: list[float] | None = None,
                   sigma: float = 4.0) -> np.ndarray:
    out = np.zeros(n)
    if not times:
        return out
    idx = np.arange(n)
    weights = weights or [1.0] * len(times)
    for t, w in zip(times, weights):
        if 0 <= t < n:
            out += w * np.exp(-0.5 * ((idx - t) / sigma) ** 2)
    return out
