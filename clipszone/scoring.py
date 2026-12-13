"""Fuse engagement signals into one "virality" curve and pick the best clip windows."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .signals import normalize, smooth

# Relative trust in each signal (renormalised over the signals that exist).
WEIGHTS = {
    "heatmap": 0.34,   # real viewer replays - the best proxy for "people want to see this"
    "chat": 0.24,      # chat explosions during streams
    "comments": 0.08,  # timestamps quoted in comments
    "audio": 0.18,     # screams, laughter, hype
    "language": 0.16,  # reaction words, punchlines, story hooks
}


@dataclass
class Candidate:
    start: float
    end: float
    peak: float
    score: float
    reasons: dict = field(default_factory=dict)
    title: str = ""
    hook: str = ""
    caption: str = ""
    hashtags: list = field(default_factory=list)
    category: str = ""
    ai_score: float | None = None
    teaser: list | None = None      # hook-first: [start, end] of the cold open (source time)
    vo_lines: dict | None = None    # voiceover script {"hook", "context", "payoff"} (None = write one)
    story: dict | None = None       # story edit plan (see story.py); start/end = its core
    quotes: list | None = None      # viewers' timestamped comments about this moment (fx.py)
    chat: dict | None = None        # chat-replay card for a plain (non-story) clip
    hook_src: str = ""              # where the hook came from: template | quote | comment | moment

    @property
    def length(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["length"] = round(self.length, 2)
        return d


def fuse(signals: dict[str, np.ndarray | None], n: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    used = {}
    for k, v in signals.items():
        if v is None or len(v) == 0 or k not in WEIGHTS:
            continue
        v = np.asarray(v, float)
        v = np.pad(v, (0, max(0, n - len(v))))[:n]
        if v.max() - v.min() < 1e-9:
            continue
        used[k] = normalize(smooth(v, 5))
    if not used:
        return np.zeros(n), {}
    total = sum(WEIGHTS[k] for k in used)
    curve = sum(used[k] * (WEIGHTS[k] / total) for k in used)
    return smooth(curve, 3), used


def _find_peaks(curve: np.ndarray, min_sep: int) -> list[int]:
    order = np.argsort(curve)[::-1]
    taken: list[int] = []
    for i in order:
        if curve[i] <= 0:
            break
        if all(abs(i - j) >= min_sep for j in taken):
            taken.append(int(i))
        if len(taken) > 60:
            break
    return taken


def _snap(t: float, bounds: list[float], max_shift: float, prefer: str) -> float:
    """Move t to the nearest sentence/shot boundary within max_shift seconds."""
    cands = [b for b in bounds if abs(b - t) <= max_shift]
    if not cands:
        return t
    if prefer == "before":
        before = [b for b in cands if b <= t]
        return max(before) if before else min(cands, key=lambda b: abs(b - t))
    after = [b for b in cands if b >= t]
    return min(after) if after else min(cands, key=lambda b: abs(b - t))


def hook_first(c: Candidate, words: list[dict], min_len: float, max_len: float,
               lead: float = 0.3, lo: float = 0.0, flash: bool = False) -> bool:
    """Re-cut a clip to open on its payoff, then rewind to the set-up.

    Output order: [peak - lead, payoff end] then [set-up start, peak - lead]. The set-up
    runs straight into the frame the clip opened on, so when the Short loops the last frame
    flows into the first. Sets c.start/c.end (the source span) and c.teaser. Returns False
    (and leaves the clip alone) when there isn't enough set-up before the peak.

    flash=True (streamer clips): a 2-second flash-forward of the moment, then the set-up and
    the moment again in full with the reaction after it, so the payoff isn't cut short."""
    p = c.peak
    a = p - lead
    target_end = p + 1.8
    ends = [w["e"] for w in words if p + 1.2 <= w["e"] <= p + 2.6]
    b = min(ends, key=lambda e: abs(e - target_end)) if ends else target_end
    b = min(b, c.end + 1.0)
    if b - a < 1.0:
        return False
    if flash:
        tb = min(b, a + 2.0)
        end = max(c.end, p + 3.0)
        s = c.start
        if end - s + (tb - a) > max_len:
            s = end + (tb - a) - max_len
        starts = [w["s"] for w in words if s <= w["s"] <= s + 1.5]
        if starts:
            s = starts[0]
        if a - s < 2.0:
            return False
        c.start, c.end, c.teaser = round(s, 2), round(end, 2), [round(a, 2), round(tb, 2)]
        return True
    s = c.start
    if b - s > max_len:
        s = b - max_len
    if b - s < min_len:
        s = max(lo, b - min_len)
    starts = [w["s"] for w in words if s <= w["s"] <= s + 1.5 and b - w["s"] >= min_len * 0.9]
    if starts:
        s = starts[0]                                  # don't open the set-up mid-word
    if a - s < 2.0:
        return False
    c.start, c.end, c.teaser = round(s, 2), round(b, 2), [round(a, 2), round(b, 2)]
    return True


def pick_clips(curve: np.ndarray, used: dict[str, np.ndarray], n_clips: int,
               min_len: float, max_len: float, sentence_spans: list[tuple[float, float, str]] | None = None,
               silence: np.ndarray | None = None) -> list[Candidate]:
    n = len(curve)
    if n < min_len:
        return [Candidate(0, float(n), n / 2, 1.0, {})]
    starts = [s for s, _, _ in sentence_spans or []]
    ends = [e for _, e, _ in sentence_spans or []]
    target = (min_len + max_len) / 2
    peaks = _find_peaks(curve, min_sep=int(max(min_len, 20)))
    cands: list[Candidate] = []
    for p in peaks:
        best = None
        for L in np.linspace(min_len, max_len, 5):
            # Clippers start a few seconds before the moment (set-up) and end shortly
            # after the payoff: ~65% of the clip before the peak, ~35% after.
            for lead in (0.5, 0.65, 0.8):
                s = max(0.0, p - L * lead)
                e = min(float(n), s + L)
                s = max(0.0, e - L)
                if starts:
                    s = _snap(s, starts, 4.0, "before")
                if ends:
                    e = _snap(e, ends, 4.0, "after")
                e = min(e, s + max_len + 2)
                if e - s < min_len * 0.8:
                    continue
                seg = curve[int(s):int(e)]
                if seg.size == 0:
                    continue
                # The strongest moment must be inside the clip with set-up before it and
                # a beat after it - never cut off at the edges.
                top = int(np.argmax(seg))
                if top < min(3.0, seg.size * 0.12) or top > seg.size - 2.5:
                    continue
                # Score: overall density + how strong the peak is + strong opening (hook)
                hook = curve[int(s):int(s) + 3].mean()
                dead = silence[int(s):int(e)].mean() if silence is not None and len(silence) >= e else 0
                sc = 0.5 * np.percentile(seg, 75) + 0.38 * seg.max() + 0.12 * hook
                sc *= 1 - 0.5 * dead
                sc *= 1 - 0.15 * abs((e - s) - target) / max(target, 1)   # mild length prior
                if best is None or sc > best.score:
                    reasons = {k: round(float(v[int(s):int(e)].max()), 3) for k, v in used.items()}
                    best = Candidate(round(float(s), 2), round(float(e), 2), float(p), float(sc), reasons)
        if best:
            cands.append(best)
    # Non-max suppression: no overlapping clips.
    cands.sort(key=lambda c: c.score, reverse=True)
    chosen: list[Candidate] = []
    for c in cands:
        if all(c.end <= o.start or c.start >= o.end for o in chosen):
            chosen.append(c)
        if len(chosen) >= n_clips:
            break
    if chosen:
        top = chosen[0].score or 1
        for c in chosen:
            c.score = round(100 * c.score / top * min(1.0, 0.6 + top), 1)
    return chosen
