"""Story edits: one Short built from several moments of a long stream, in order -
the set-up, the moment itself, and what happened next - instead of one continuous cut.

This is how the big stream-clip channels edit (e.g. an IRL stream: "Speed sees the album"
-> "chat says buy it for Rudy" -> "he gives it to him in the car"). The planner picks
sentences around the peak that share its topic (same names/things mentioned) or that the
audience reacted to, keeps them in story order, and adds a real chat-replay card where
chat exploded, labelled with what chat was spamming.
"""
from __future__ import annotations

import re
from collections import Counter

import numpy as np

from . import textkit as tk
from .signals import transcript as tr
from .signals.chat import CHAT_DELAY

BEFORE, AFTER = 150.0, 75.0      # how far from the peak the story may reach (seconds)
CORE_BEFORE, CORE_AFTER = 9.0, 6.0
MAX_UNIT = 7.0                   # longest single sentence used outside the core
CHAT_CARD = 2.2                  # seconds the chat card stays on screen
MAX_MOMENTS = 4                  # more than this and the story turns into a blur
STORY_MAX = 40.0                 # seconds: longer stories lose viewers
MIN_WPM = 70                     # sparser speech means an unreliable transcript: no story
JOIN_GAP = 4.0                   # moments closer than this play through (no cut)
JUMP = 6.0                       # a cut that skips more than this gets a transition


def _units(words: list[dict], lo: float, hi: float) -> list[dict]:
    """Sentences in [lo, hi] as units {s, e, text, keys}; long ones are cut at pauses."""
    out = []
    for s, e, text in tr.sentences([w for w in words if lo <= w["s"] and w["e"] <= hi], gap=0.6):
        if e - s < 0.6 or len(text.split()) < 2:
            continue
        out.append({"s": s, "e": e, "text": text,
                    "keys": {k for k in tk.keywords(text, 8)}})
    return out


def _norm(msg: str) -> str:
    m = re.sub(r"(.)\1{2,}", r"\1\1", msg.lower())            # "buyyyy" -> "buyy"
    m = re.sub(r"[^a-z0-9' ]+", " ", m)
    return re.sub(r"\s+", " ", m).strip()


def chat_phrase(msgs: list[tuple]) -> str:
    """What chat was spamming: the most repeated 2-4 word phrase (else word)."""
    grams: Counter = Counter()
    for m in msgs:
        toks = _norm(m[-1]).split()
        seen = set()
        for n in (4, 3, 2, 1):
            for i in range(len(toks) - n + 1):
                g = " ".join(toks[i:i + n])
                if n == 1 and (g in tk.STOP or len(g) < 3 and g not in ("w", "l")):
                    continue
                if g not in seen:
                    seen.add(g)
                    grams[g] += 1
    # The most spammed word, then the longest phrase around it that most of those
    # messages share ("buy" -> "buy for rudi").
    words = [(c, g) for g, c in grams.items() if " " not in g and c >= 3]
    if not words:
        return ""
    top_c, top = max(words)
    best, best_key = top, (1, top_c)
    for g, c in grams.items():
        toks = g.split()
        if len(toks) > 1 and top in toks and c >= max(3, 0.35 * top_c) \
                and not all(t in tk.STOP for t in toks) and toks[-1] not in tk.STOP:
            key = (len(toks), c)
            if key > best_key:
                best, best_key = g, key
    return best


def chat_card(chat_msgs: list[tuple], lo: float, hi: float, peak: float) -> dict | None:
    """The moment chat exploded near the peak: {cause, msgs, label}. `cause` is when the
    thing chat reacts to happened (messages arrive ~CHAT_DELAY s later)."""
    if not chat_msgs or len(chat_msgs) < 20:
        return None
    times = np.array([m[0] for m in chat_msgs])
    a, b = max(lo, peak - 40), min(hi, peak + 30)
    sel = (times >= a + CHAT_DELAY) & (times <= b + CHAT_DELAY)
    if sel.sum() < 8:
        return None
    t = times[sel]
    # busiest 5-second window
    best_t, best_n = t[0], 0
    for x in t:
        n = int(((t >= x) & (t < x + 5)).sum())
        if n > best_n:
            best_t, best_n = x, n
    window = [m for m in chat_msgs if best_t - 2 <= m[0] <= best_t + 6]
    if len(window) < 6:
        return None
    msgs = [(m[1] if len(m) > 2 else "", m[-1]) for m in window][-11:]
    phrase = chat_phrase(window)
    return {"cause": float(best_t - CHAT_DELAY), "msgs": msgs,
            "label": f"CHAT : {phrase}" if phrase else ""}


def needs_words(words: list[dict], peak: float, duration: float) -> tuple[float, float] | None:
    """The story window around `peak` if its transcript is too sparse to plan from (long
    streams are only transcribed around the candidate moments), else None."""
    a, b = max(0.0, peak - BEFORE), min(duration, peak + AFTER)
    ws = sorted((w for w in words if a <= w["s"] <= b), key=lambda w: w["s"])
    covered = sum((y["s"] - x["s"]) if y["s"] - x["e"] < 3 else (x["e"] - x["s"])
                  for x, y in zip(ws, ws[1:]))
    return (a, b) if covered < (b - a) * 0.7 else None   # big stretches never transcribed


def plan(peak: float, start: float, end: float, words: list[dict], curve: np.ndarray,
         chat_msgs: list[tuple] | None, duration: float, min_len: float, max_len: float,
         taken: list[tuple[float, float]] | None = None,
         media_lo: float = 0.0, media_hi: float | None = None) -> dict | None:
    """Pick the story segments for the moment at `peak` (clip candidate start..end).
    Returns {"segments": [[a, b], ...] in source time and story order, "core": [a, b],
    "chat": chat card or None, "length": output seconds}, or None when there is not
    enough transcript to tell a story (the caller then renders the plain clip)."""
    max_len = min(max_len, STORY_MAX)
    min_len = min(min_len, max_len - 8)
    hi_lim = min(duration, media_hi if media_hi is not None else duration)
    lo, hi = max(media_lo, peak - BEFORE), min(hi_lim, peak + AFTER)
    near = [w for w in words if peak - 30 <= w["s"] <= peak + 30]
    if len(near) < MIN_WPM:          # a story needs people actually talking around the moment
        return None
    units = _units(words, lo, hi)
    if len(units) < 4:
        return None
    taken = taken or []

    def is_taken(u):
        return any(u["s"] < b and a < u["e"] for a, b in taken)

    core_a = max(lo, min(start, peak - CORE_BEFORE))
    core_b = min(hi, max(peak + CORE_AFTER, min(end, peak + CORE_AFTER + 4)))
    core = [u for u in units if u["e"] > core_a and u["s"] < core_b]
    if not core:
        return None
    ca, cb = min(u["s"] for u in core), max(u["e"] for u in core)
    if cb - ca > max_len * 0.6:                       # the core alone must leave room
        cb = ca + max_len * 0.6
        core = [u for u in core if u["s"] < cb]
        cb = max(u["e"] for u in core)
    keys = set().union(*(u["keys"] for u in core))
    cv = curve if curve is not None and len(curve) else np.zeros(int(duration) + 1)
    ref = float(np.percentile(cv, 90)) or 1.0

    def score(u):
        seg = cv[int(u["s"]):max(int(u["s"]) + 1, int(np.ceil(u["e"])))]
        hype = float(seg.mean()) / ref if seg.size else 0.0
        topic = len(u["keys"] & keys)
        dist = abs(u["s"] - peak) / BEFORE
        return 0.9 * hype + 0.8 * min(topic, 3) - 0.35 * dist

    pool = [u for u in units if (u["e"] <= ca or u["s"] >= cb) and u["e"] - u["s"] <= MAX_UNIT
            and not is_taken(u)]
    budget = (min_len + max_len) / 2 - (cb - ca)
    chosen: list[dict] = []
    after_used = 0.0
    for u in sorted(pool, key=score, reverse=True):
        ln = u["e"] - u["s"]
        if score(u) < 0.45 or ln > budget:
            continue
        if u["s"] >= cb and after_used + ln > max_len * 0.3:
            continue                                   # the story is mostly the build-up
        chosen.append(u)
        budget -= ln
        if u["s"] >= cb:
            after_used += ln
        if budget < 1.5:
            break
    def merge(units):
        out: list[list] = []
        for a, b, sc in sorted(units):
            a, b = max(lo, a - 0.12), min(hi, b + 0.2)
            if out and a - out[-1][1] < JOIN_GAP:
                out[-1][1] = max(out[-1][1], b)
                out[-1][2] = max(out[-1][2], sc)
            else:
                out.append([a, b, sc])
        return out
    merged = merge([(u["s"], u["e"], score(u)) for u in chosen] + [(ca, cb, 99.0)])
    while len(merged) > MAX_MOMENTS:                  # fewer, longer moments read better
        k = min(range(len(merged)), key=lambda i: merged[i][2])
        merged.pop(k)
    merged = [[a, b] for a, b, _ in merged]
    length = sum(b - a for a, b in merged)
    if len(merged) < 2 or length < min_len * 0.6:
        return None                                    # nothing to build a story from
    while length > max_len and len(merged) > 1:      # drop the earliest set-up first
        k = 0 if merged[0][0] < ca else len(merged) - 1
        length -= merged[k][1] - merged[k][0]
        merged.pop(k)
    card = chat_card(chat_msgs or [], lo, hi, peak)
    if card and not any(a - 2 <= card["cause"] <= b + 2 for a, b in merged):
        card = None
    return {"segments": [[round(a, 3), round(b, 3)] for a, b in merged],
            "core": [round(ca, 3), round(cb, 3)], "chat": card, "length": round(length, 2)}


def transitions(cut_times: list[float], seed: int = 0,
                jumps: list[float] | None = None) -> list[tuple[float, str]]:
    """A transition on each story cut that jumps ahead in time (`jumps`: seconds skipped
    at each cut; small skips stay plain cuts), rotating so no two in a row look the same."""
    kinds = ("glitch", "whip", "leak")
    out = []
    for i, t in enumerate(cut_times):
        if jumps is not None and i < len(jumps) and jumps[i] < JUMP:
            continue
        out.append((t, kinds[(seed + len(out)) % 3]))
    return out
