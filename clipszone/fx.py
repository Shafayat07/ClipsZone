"""The "funny / hype edit" layer that clippers add on top of the cut, and that works even
when nobody talks (crowd noise, gameplay, IRL action):

- impact: on the big moment the frame freezes for a beat (zoom + shake + hit sound + flash);
- instant replay: right after the reaction the moment plays again in slow motion with a
  REPLAY tag and a rewind sound - the classic sports / IRL stream-clip edit;
- viewer quotes: the funniest comments that quote a timestamp inside the clip
  ("4:12 bro really thought he was LeBron 💀") pop up as comment stickers at that moment,
  and the best one becomes the hook instead of a generic template.
"""
from __future__ import annotations

import re

from .signals.comments import TS

FREEZE = 0.45            # seconds the impact frame holds
REPLAY_BEFORE = 1.8      # replay starts this long before the peak
REPLAY_AFTER = 0.7       # ...and ends this long after it
REPLAY_SPEED = 0.55
REACTION = 1.3           # real-time reaction shown before the replay


def add_impact(keep: list[tuple], peak: float, *, replay: bool = True,
               skip_first: bool = False) -> tuple[list[tuple], dict | None]:
    """Insert a freeze on `peak` (clip-relative source time) and, after the reaction, a
    slow-motion replay of the moment. `keep` is the output-ordered list of (a, b[, speed])
    ranges; returns the new list and {"impact": t, "replay": (t0, t1)} in OUTPUT time, or
    the list unchanged and None when the peak isn't in a normal-speed range."""
    out, info, t = [], None, 0.0
    for i, k in enumerate(keep):
        a, b = k[0], k[1]
        sp = k[2] if len(k) > 2 else 1.0
        seg_out = (b - a) / sp if sp else (b - a)
        if info is None and sp == 1.0 and a + 0.15 < peak < b - 0.2 and not (skip_first and i == 0):
            imp = t + (peak - a)
            out.append((a, peak))
            out.append((peak, peak + FREEZE, 0.0))
            info = {"impact": round(imp, 3)}
            react_end = min(b, peak + REACTION)
            out.append((peak, react_end))
            if replay and peak - a > 0.6:
                r0 = max(a, peak - REPLAY_BEFORE)
                r1 = min(b, peak + REPLAY_AFTER)
                start = imp + FREEZE + (react_end - peak)
                out.append((r0, r1, REPLAY_SPEED))
                info["replay"] = (round(start, 3), round(start + (r1 - r0) / REPLAY_SPEED, 3))
            if b - react_end > 0.1:
                out.append((react_end, b))
            t += seg_out + FREEZE + ((info["replay"][1] - info["replay"][0]) if "replay" in info else 0)
            continue
        out.append(k)
        t += seg_out
    return (out, info) if info else (keep, None)


def trim_to(keep: list[tuple], max_out: float) -> list[tuple]:
    """Cut the END of the timeline so it lasts at most `max_out` seconds."""
    out, t = [], 0.0
    for k in keep:
        a, b = k[0], k[1]
        sp = k[2] if len(k) > 2 else 1.0
        ln = (b - a) / sp if sp else (b - a)
        if t + ln <= max_out:
            out.append(k); t += ln
            continue
        room = max_out - t
        if room > 0.3:
            if sp == 0:
                out.append((a, a + room, 0.0))
            else:
                nb = a + room * sp
                out.append((a, nb, sp) if len(k) > 2 else (a, nb))
        break
    return out


URL = re.compile(r"https?://\S+|www\.\S+")
TS_WITH_AT = re.compile(r"(?i)(?:\b(?:at|around)\s+|@\s*)?" + TS.pattern)


def quotes(comments: list[dict], a: float, b: float, n: int = 2) -> list[dict]:
    """Comments that quote a timestamp inside [a, b]: [{t, text, likes, author}], funniest
    (most liked) first. The timestamp itself is removed from the text."""
    out = []
    for c in comments or []:
        text = c.get("text") or ""
        if URL.search(text) or len(text) > 220:
            continue
        for h, m, s in TS.findall(text):
            t = int(h or 0) * 3600 + int(m) * 60 + int(s)
            if a - 3 <= t <= b:
                clean = TS_WITH_AT.sub(" ", text)
                clean = re.sub(r"\s+", " ", clean).strip(" -:|,.")
                if 3 <= len(clean) <= 90:
                    out.append({"t": float(t), "text": clean, "likes": int(c.get("like_count") or 0),
                                "author": (c.get("author") or "").lstrip("@")[:24]})
                break
    out.sort(key=lambda q: -q["likes"])
    seen, best = set(), []
    for q in out:
        key = q["text"].lower()[:40]
        if key not in seen:
            seen.add(key)
            best.append(q)
        if len(best) >= n:
            break
    return best


def hook_from_quotes(qs: list[dict], max_chars: int = 44) -> str:
    """A real viewer's line makes a better hook than a template - if one is short."""
    for q in qs:
        t = q["text"]
        if len(t) <= max_chars and len(t.split()) >= 2:
            return t
    return ""


def short_count(n: int) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e3 else str(n)
