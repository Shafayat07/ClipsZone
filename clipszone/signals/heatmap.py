"""YouTube "Most replayed" heatmap -> per-second curve."""
from __future__ import annotations

import numpy as np


def heatmap_curve(info: dict, n: int) -> np.ndarray | None:
    hm = info.get("heatmap") or []
    if not hm:
        return None
    out = np.zeros(n)
    for seg in hm:
        a, b = int(seg.get("start_time", 0)), int(np.ceil(seg.get("end_time", 0)))
        out[max(a, 0):min(b, n)] = seg.get("value", 0)
    # The first ~5% of every video is inflated (everyone sees the start) - damp it.
    head = max(1, int(n * 0.05))
    out[:head] *= np.linspace(0.3, 1.0, head)
    return out
