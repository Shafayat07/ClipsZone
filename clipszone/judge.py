"""The free, offline "viral judge".

It does what the Claude judge did, with rules taken from how clipping channels edit:
  * scores each candidate on hook strength, payoff timing, intensity, how well it stands
    on its own, speech pace, dead air and laughter
  * classifies the moment (funny / rage / shock / clutch / story / hot take / wholesome)
  * writes the on-screen hook, title, description and hashtags
  * picks an edit style automatically from the kind of video
"""
from __future__ import annotations

import hashlib
import re

import numpy as np

from . import textkit as tk
from .emoji import strip_emoji
from .scoring import Candidate
from .signals.transcript import HOOK_WORDS, sentences

CATEGORY_TAGS = {"funny": "#funny", "rage": "#rage", "shock": "#crazy", "clutch": "#gaming",
                 "story": "#storytime", "hot_take": "#podcast", "wholesome": "#wholesome",
                 "other": "#viral"}


# --------------------------------------------------------------------- helpers
def _words_in(words: list[dict], a: float, b: float) -> list[dict]:
    return [w for w in words if a <= w["s"] < b]


def _hook_hits(text: str) -> float:
    low = " " + text.lower() + " "
    score = sum(v for k, v in HOOK_WORDS.items() if f" {k} " in low or f" {k}," in low)
    score += sum(v for k, v in tk.MULTI_HYPE.items() if k in low)
    return score + 2 * len(tk.LAUGH.findall(text))


def creator_name(info: dict | None) -> str:
    if not info:
        return ""
    name = info.get("channel") or info.get("uploader") or ""
    name = re.sub(r"\b(official|clips?|tv|vods?|highlights?|live|channel|archive|shorts)\b", "",
                  name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" -|_")
    return name if 2 <= len(name) <= 24 else ""


def _pick(options: list[str], seed: float, name: str, avoid: set[str] | None = None) -> str:
    opts = [o for o in options if name or "{name}" not in o] or options
    fresh = [o for o in opts if o not in (avoid or set())] or opts
    h = int(hashlib.md5(f"{seed:.1f}".encode()).hexdigest(), 16)
    return fresh[h % len(fresh)]


# --------------------------------------------------------------------- scoring
def features(c: Candidate, words: list[dict], curve: np.ndarray,
             silence: np.ndarray | None) -> dict[str, float]:
    a, b = int(c.start), max(int(c.end), int(c.start) + 1)
    seg = curve[a:b] if curve.size else np.zeros(1)
    if seg.size == 0:
        seg = np.zeros(1)
    ws = _words_in(words, c.start, c.end)
    text = " ".join(w["w"] for w in ws)
    L = max(c.length, 1)

    hook = float(np.clip(seg[:3].mean() / (seg.mean() + 1e-6) * 0.5, 0, 1))
    first = ws[0]["w"] if ws else ""
    first_sent = text.split(".")[0] if text else ""
    if ws and not tk.FILLER_START.match(first):
        hook = min(1.0, hook + 0.2)
    if _hook_hits(" ".join(w["w"] for w in ws[:8])) > 0 or first_sent.strip().endswith("?"):
        hook = min(1.0, hook + 0.2)

    rel_peak = float(np.argmax(seg)) / max(seg.size - 1, 1)
    payoff = 1.0 if 0.45 <= rel_peak <= 0.88 else max(0.0, 1 - abs(rel_peak - 0.66) * 2.2)

    standalone = 1.0
    if ws and tk.FILLER_START.match(first):
        standalone -= 0.35                       # starts with "and / but / he / that..."
    if ws and not re.search(r"[.!?]$", ws[-1]["w"]):
        nxt = [w for w in words if c.end <= w["s"] < c.end + 0.4]
        if nxt:
            standalone -= 0.25                   # cut mid-sentence
    standalone = max(standalone, 0.0)

    wps = len(ws) / L
    speech = 0.5 if not words else float(np.clip(1 - abs(wps - 2.8) / 2.8, 0, 1))
    dead = float(silence[a:b].mean()) if silence is not None and silence.size >= b else 0.0
    laughs = len(tk.LAUGH.findall(text))
    emotion = min(1.0, _hook_hits(text) / (L / 6 + 1))
    return {"hook": hook, "payoff": payoff, "intensity": float(np.percentile(seg, 75)),
            "peak": float(seg.max()), "standalone": standalone, "speech": speech,
            "dead_air": dead, "laughs": min(1.0, laughs / 3), "emotion": emotion}


WEIGHTS = {"hook": 0.18, "payoff": 0.10, "intensity": 0.18, "peak": 0.14, "standalone": 0.14,
           "speech": 0.06, "laughs": 0.08, "emotion": 0.12}


def judge(cands: list[Candidate], words: list[dict], curve: np.ndarray,
          silence: np.ndarray | None = None) -> list[Candidate]:
    for c in cands:
        f = features(c, words, curve, silence)
        s = sum(WEIGHTS[k] * f[k] for k in WEIGHTS) * (1 - 0.6 * f["dead_air"])
        c.ai_score = round(100 * min(1.0, s / 0.75), 1)
        c.reasons = {**c.reasons, "hook": round(f["hook"], 2), "standalone": round(f["standalone"], 2)}
        c.score = round(0.6 * c.ai_score + 0.4 * c.score, 1)
    cands.sort(key=lambda c: c.score, reverse=True)
    return cands


def tighten(c: Candidate, words: list[dict], min_len: float) -> None:
    """Drop a leading filler sentence ("and so, um...") and end on a sentence boundary."""
    ws = _words_in(words, c.start, c.end)
    if not ws:
        return
    spans = sentences(ws)
    if len(spans) > 2 and tk.FILLER_START.match(spans[0][2]) and len(spans[0][2].split()) < 8:
        new_start = spans[1][0] - 0.15
        if c.end - new_start >= min_len and new_start < c.peak - 2:
            c.start = round(max(c.start, new_start), 2)
    last_end = max((e for _, e, t in spans if re.search(r"[.!?]$", t) and e > c.peak + 1), default=None)
    if last_end and c.end - last_end < 6 and last_end - c.start >= min_len:
        c.end = round(last_end + 0.35, 2)


# --------------------------------------------------------------------- text
def category(c: Candidate, words: list[dict]) -> str:
    text = " " + " ".join(w["w"] for w in _words_in(words, c.start, c.end)).lower() + " "
    scores = {k: sum(text.count(f" {p}") for p in v) for k, v in tk.CATEGORY_WORDS.items()}
    scores["funny"] += 2 * len(tk.LAUGH.findall(text))
    if c.reasons.get("chat", 0) > 0.7:
        scores["funny"] += 1
        scores["shock"] += 1
    if c.reasons.get("audio", 0) > 0.8 and any(p in text for p in tk.PROFANITY):
        scores["rage"] += 2
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "other"


def best_quote(c: Candidate, words: list[dict]) -> str:
    ws = _words_in(words, c.start, c.end)
    best, best_s = "", -1.0
    for a, b, text in sentences(ws):
        toks = text.split()
        if not 3 <= len(toks) <= 12:
            continue
        clean = tk.FILLER_START.sub("", text).strip(" ,")
        s = _hook_hits(text) + (1.5 if text.endswith(("!", "?")) else 0)
        s += 2 / (1 + abs((a + b) / 2 - c.peak) / 5)          # near the peak
        s -= 0.5 * (len(toks) > 9)
        if s > best_s and len(clean.split()) >= 3:
            best, best_s = clean, s
    toks = best.split()
    if len(toks) > 8:
        best = " ".join(toks[:8]) + "..."
    return best.strip().rstrip(",;:")


# Reaction emoji the top clipping channels end their titles with, per clip category.
TITLE_EMOJI = {"funny": ["😭", "💀", "😂"], "rage": ["💀", "😡"], "shock": ["😳", "🤯", "💀"],
               "clutch": ["🔥", "🥶"], "story": ["👀", "😳"], "hot_take": ["👀", "🤔"],
               "wholesome": ["🥹", "❤️"], "other": ["👀", "🔥", "😭"]}


def _frac(seed: float) -> float:
    return int(hashlib.md5(f"t{seed:.1f}".encode()).hexdigest(), 16) % 1000 / 1000


def _fit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-|")
    return cut + "..."


def clean_topic(video_title: str, limit: int = 28) -> str:
    """The show / movie / stream topic from a source video title, or "" if it's too long
    or too noisy to put in a sentence."""
    t = strip_emoji(video_title.split("|")[0])
    t = re.sub(r"\[.*?\]|\(.*?\)|#\w+", "", t)
    t = re.sub(r"\b(full|movie|scene|scenes|clip|clips|official|hd|4k|1080p|episode|ep\.?\s*\d+|"
               r"season\s*\d+|s\d+e\d+|part\s*\d+|trailer)\b", "", t, flags=re.I)
    t = re.sub(r"\s{2,}", " ", t).strip(" -:,.")
    return t if 2 <= len(t) <= limit else ""


def short_topic(video_title: str, limit: int = 26) -> str:
    """What the stream / video is, in a few words, for an on-screen label: the first part
    of the title before an emoji, "|", " - " or ":" ("irl stream in China")."""
    parts = re.split(r"[|:()\[\]]| - | – |[\U0001F000-\U0001FAFF\u2600-\u27BF]", video_title or "")
    head = next((x for x in (re.sub(r"#\w+", "", x).strip(" -,.!") for x in parts) if x), "")
    head = re.sub(r"\s{2,}", " ", head)
    while len(head) > limit and " " in head:                   # long titles: first words
        head = head.rsplit(" ", 1)[0]
    head = head.strip(" -,.!")
    return head if len(head.split()) >= 2 and len(head) <= limit else ""


def _one_emoji(text: str, emojis: list[str], seed: float) -> str:
    """Exactly one emoji, at the end."""
    return f"{strip_emoji(text).rstrip(' .')} {_pick(emojis, seed, '')}"


def format_title(fmt: str, c: Candidate, name: str, video_title: str, title_max: int,
                 emojis: list[str], used: set[str]) -> str:
    """Upload title for a clip in one of the profile title formats:
    sentence  -> "He knew exactly what he was doing 💀"   (sentence case, exactly one emoji)
    streamer  -> "xQc can't believe what chat did 😭 #xqc" (creator, one emoji, creator tag)
    """
    topic = clean_topic(video_title)
    streamer = fmt == "streamer" and bool(name)
    pool = tk.STREAMER_TITLES if streamer else tk.SENTENCE_TITLES
    if not streamer:
        name = ""       # sentence titles are about the scene, not the source channel
    taken = {u[2:] for u in used if u.startswith("t:")}

    def usable(cat: str) -> list[str]:
        return [o for o in pool.get(cat, []) if (topic or "{topic}" not in o)
                and (name or "{name}" not in o) and o not in taken]
    # the clip's own category first, then the general pool, then allow repeats
    opts = usable(c.category) or usable("other") or [o for o in pool["other"] if name or "{name}" not in o]
    tpl = _pick(opts, c.start, name)
    used.add("t:" + tpl)
    sent = tpl.format(name=name, topic=topic).strip()
    sent = sent[0].upper() + sent[1:]
    tag = ""
    if fmt == "streamer" and name:
        tag = " #" + re.sub(r"\W", "", name).lower()
    return _one_emoji(_fit(sent, title_max - len(tag) - 2), emojis, c.start) + tag


def write_text(c: Candidate, words: list[dict], info: dict | None, video_title: str,
               url: str = "", used_hooks: set[str] | None = None, style=None) -> None:
    """Fill in category, hook, title, hashtags and description. `used_hooks` (shared across
    the clips of one video) keeps every clip's hook different. Title length, emoji use and
    niche hashtags follow the style, which is tuned from the channel study."""
    title_max = getattr(style, "title_max", 60)
    emoji_share = getattr(style, "title_emoji", 0.4)
    style_tags = list(getattr(style, "tags", ("#viral",)))
    used_hooks = used_hooks if used_hooks is not None else set()
    name = creator_name(info)
    if not c.category:
        c.category = category(c, words)
    quote = best_quote(c, words)
    if not c.hook:
        opts = HOOK_OPTIONS(c.category, bool(quote) and quote not in used_hooks)
        opts = opts + [o for o in HOOK_OPTIONS("other", False) if o not in opts]
        tpl = _pick(opts, c.start, name, used_hooks)
        used_hooks.add(tpl)
        if "{quote}" in tpl:
            used_hooks.add(quote)
        hook = tpl.format(name=name, quote=quote).strip()
        c.hook = re.sub(r"\s+", " ", hook)[:60]
        c.hook_src = "quote" if "{quote}" in tpl else "template"
    fmt = getattr(style, "title_format", "pipe")
    emojis = list(getattr(style, "title_emojis", ()) or TITLE_EMOJI.get(c.category, TITLE_EMOJI["other"]))
    if not c.title and fmt in ("sentence", "streamer"):
        c.title = format_title(fmt, c, name, video_title, title_max, emojis, used_hooks)
    elif c.title and fmt in ("sentence", "streamer"):
        # a judge (Ollama/Claude) wrote it: keep the words, enforce exactly one emoji
        c.title = _one_emoji(_fit(c.title, title_max), emojis, c.start)
    if not c.title:
        base = strip_emoji(c.hook).strip().strip('"').rstrip(".")
        # Top clipping titles run ~50 characters: add the source video's topic to short ones.
        topic = video_title.split("|")[0].strip() if len(base) < 32 else ""
        title = base
        if name and name.lower() not in (base + " " + topic).lower():
            title = f"{title} | {name}"
        if topic:
            title = f"{title} | {topic}"
        title = _fit(title, title_max)
        if _frac(c.start) < emoji_share and not re.search(r"[\U0001F300-\U0001FAFF]", title):
            title = f"{title} {_pick(TITLE_EMOJI.get(c.category, TITLE_EMOJI['other']), c.start, '')}"
        c.title = title
    elif fmt == "pipe":
        c.title = _fit(c.title, max(title_max, 70))
    if not c.hashtags:
        tags = ["#shorts"]
        if name and fmt != "sentence":
            tags.append("#" + re.sub(r"\W", "", name).lower())
        tags.append(CATEGORY_TAGS.get(c.category, "#viral"))
        tags += style_tags
        tags += ["#" + k for k in tk.keywords(" ".join(w["w"] for w in _words_in(words, c.start, c.end)), 2)]
        seen = []
        for t in tags:
            if len(t) > 2 and t not in seen:
                seen.append(t)
        c.hashtags = seen[:6]
    c.caption = (f"{c.title}\n\n"
                 + (f"Full video: {video_title}\n{url}\n\n" if video_title else "")
                 + " ".join(c.hashtags))


def HOOK_OPTIONS(cat: str, has_quote: bool) -> list[str]:  # noqa: N802
    opts = tk.HOOKS.get(cat, tk.HOOKS["other"])
    if not has_quote:
        opts = [o for o in opts if "{quote}" not in o] or tk.HOOKS["other"][1:]
    return opts


# --------------------------------------------------------------------- auto style
def auto_style(info: dict | None, has_chat: bool, words: list[dict], duration: float,
               cuts_per_min: float | None, face_hint: str | None = None) -> str:
    """Choose the edit preset from what the video is."""
    title = ((info or {}).get("title", "") + " " + (info or {}).get("channel", "")).lower()
    wpm = len(words) / max(duration / 60, 1) if words else None
    if has_chat or (info or {}).get("was_live") or re.search(r"\b(stream|vod|live|twitch|kick)\b", title):
        return "streamer"
    if re.search(r"\b(podcast|interview|episode|ep\.?\s*\d|talk|conversation)\b", title):
        return "podcast"
    if re.search(r"\b(movie|film|scene|series|season|s\d+e\d+|episode|anime|trailer)\b", title):
        return "movie"
    if re.search(r"\b(highlights?|goal|nba|nfl|ufc|boxing|fifa|edit|montage)\b", title):
        return "edit"
    if wpm is not None and wpm < 40:
        return "edit"                       # little talking: music/action content
    if face_hint == "facecam":
        return "streamer"
    if cuts_per_min is not None and cuts_per_min > 8 and (wpm or 0) < 140:
        return "movie"
    if face_hint in ("face", "duo") or (wpm or 0) > 130:
        return "podcast"
    return "streamer"
