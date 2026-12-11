"""Timestamps quoted in comments ("2:13 I'm crying") -> curve, weighted by likes."""
from __future__ import annotations

import math
import re

import numpy as np

from . import gaussian_bumps

TS = re.compile(r"(?<![\d:])(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?![\d:])")


def comment_times(comments: list[dict], duration: float) -> tuple[list[float], list[float]]:
    times, weights = [], []
    for c in comments or []:
        text = c.get("text") or ""
        for h, m, s in TS.findall(text):
            t = int(h or 0) * 3600 + int(m) * 60 + int(s)
            if 0 < t < duration:
                times.append(float(t))
                weights.append(1 + math.log1p(c.get("like_count") or 0))
    return times, weights


def comments_curve(comments: list[dict], n: int) -> np.ndarray | None:
    times, weights = comment_times(comments, n)
    if len(times) < 2:
        return None
    # people quote the *start* of the moment; spread the bump slightly forward
    return gaussian_bumps(n, [t + 3 for t in times], weights, sigma=5)
