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



# YouTube's own chat emotes (":face-blue-smiling:", ":yt:") and channel emotes have no
# Unicode character. Map the common faces to a real emoji and drop the rest, so chat cards
# never show raw ":code:" text.
EMOTE_WORDS = [("laugh", "😂"), ("rofl", "🤣"), ("joy", "😂"), ("cry", "😭"), ("tear", "😭"),
               ("heart", "😍"), ("love", "😍"), ("smil", "😊"), ("happy", "😊"), ("fire", "🔥"),
               ("skull", "💀"), ("dead", "💀"), ("shock", "😮"), ("open-mouth", "😮"), ("wow", "😮"),
               ("sweat", "😅"), ("think", "🤔"), ("angry", "😡"), ("rage", "😡"), ("clap", "👏"),
               ("thumb", "👍"), ("goat", "🐐"), ("crown", "👑"), ("eyes", "👀"), ("salute", "🫡")]
_CODE = re.compile(r":([a-z0-9][a-z0-9_\-]{1,40}):", re.I)


def emote_for_code(code: str) -> str:
    low = code.lower()
    return next((e for k, e in EMOTE_WORDS if k in low), "")


def emote(e: dict) -> str:
    eid = e.get("emojiId") or ""
    if eid and not re.search(r"[A-Za-z0-9/_:-]", eid):       # a real Unicode emoji
        return eid
    for sc in e.get("shortcuts") or []:
        got = emote_for_code(sc.strip(":"))
        if got:
            return got
    return ""


def clean_text(text: str) -> str:
    text = _CODE.sub(lambda m: emote_for_code(m.group(1)), text or "")
    return re.sub(r"\s{2,}", " ", text).strip()

def parse_live_chat(path: pathlib.Path, authors: bool = False) -> list[tuple]:
    """[(seconds, text)], or [(seconds, author, text)] with authors=True (chat cards)."""
    msgs: list[tuple] = []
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
            text, author = "", ""
            for a in act.get("actions", []):
                item = (a.get("addChatItemAction") or {}).get("item") or {}
                r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
                if not r:
                    continue
                author = (r.get("authorName") or {}).get("simpleText", "") or author
                for run in (r.get("message") or {}).get("runs", []):
                    if "text" in run:
                        text += run["text"]
                    elif "emoji" in run:
                        text += " " + emote(run["emoji"]) + " "
            text = clean_text(text)
            if text:
                msgs.append((int(off) / 1000, author, text) if authors else (int(off) / 1000, text))
    return msgs


def chat_curve(msgs: list[tuple[float, str]], n: int) -> np.ndarray | None:
    if len(msgs) < 20:
        return None
    rate = np.zeros(n)
    hype = np.zeros(n)
    for m in msgs:
        t, text = m[0], m[-1]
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
