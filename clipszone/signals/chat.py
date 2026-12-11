"""Live-chat replay -> hype curve.

Chat reacts a few seconds *after* the moment, so the curve is shifted earlier.
Messages containing laugh/hype emotes or "clip it" count extra.
"""
from __future__ import annotations

import json
import pathlib
import re

import numpy as np

HYPE = re.compile(
    r"(LUL|KEKW|OMEGALUL|LMAO+|LMFAO|ICANT|😂|🤣|💀|☠|😭|HAHA+|xD|W+\b|POG|POGGERS|"
    r"no ?way|clip (it|that)|CLIP|\bbro\b|wtf|WHAT|OMG|💯|🔥)", re.I)
CHAT_DELAY = 6  # seconds between an event and chat reacting


def parse_live_chat(path: pathlib.Path) -> list[tuple[float, str]]:
    msgs: list[tuple[float, str]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            act = obj.get("replayChatItemAction") or {}
            off = act.get("videoOffsetTimeMsec") or obj.get("videoOffsetTimeMsec")
            if off is None:
                continue
            text = ""
            for a in act.get("actions", []):
                item = (a.get("addChatItemAction") or {}).get("item") or {}
                r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
                if not r:
                    continue
                for run in (r.get("message") or {}).get("runs", []):
                    if "text" in run:
                        text += run["text"]
                    elif "emoji" in run:
                        sc = run["emoji"].get("shortcuts") or [""]
                        text += " " + (run["emoji"].get("emojiId") if len(run["emoji"].get("emojiId", "")) < 4 else sc[0]) + " "
            if text:
                msgs.append((int(off) / 1000, text))
    return msgs


def chat_curve(msgs: list[tuple[float, str]], n: int) -> np.ndarray | None:
    if len(msgs) < 20:
        return None
    rate = np.zeros(n)
    hype = np.zeros(n)
    for t, text in msgs:
        i = int(t) - CHAT_DELAY
        if 0 <= i < n:
            rate[i] += 1
            hits = len(HYPE.findall(text))
            hype[i] += min(hits, 3) * (3 if re.search(r"clip", text, re.I) else 1)
    # Messages per second relative to the local baseline (a busy stream is always busy).
    win = 120
    k = np.ones(win) / win
    base = np.convolve(rate, k, mode="same") + 0.5
    rel = rate / base
    return rel + 0.8 * hype / (base + 1)
