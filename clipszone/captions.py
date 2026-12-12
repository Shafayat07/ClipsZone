"""Animated word-by-word captions (ASS subtitles) - the "Hormozi / MrBeast" look.

Each chunk of N words pops in; the word currently being spoken is recoloured
(and optionally boxed), exactly like CapCut/Submagic auto-captions.
"""
from __future__ import annotations

import re

from . import config
from . import textkit as tk
from .emoji import emoji_png, find_emoji, strip_emoji
from .styles import CaptionStyle, Style


def _bgr(hex_rgb: str, alpha: str = "00") -> str:
    h = hex_rgb.lstrip("#").upper().rjust(6, "0")
    return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}"


def _inline(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#").upper().rjust(6, "0")
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&"


def _ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


_LATIN = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF]")


def renderable(w: str) -> bool:
    """Words the caption fonts can draw. Chinese/Japanese/Korean etc. have no glyphs in
    them and would leave holes in a line, so those words are left out of the captions."""
    return bool(_LATIN.search(w or ""))


def _clean_word(w: str, upper: bool) -> str:
    w = w.strip()
    w = re.sub(r"^[\"'“”]+|[\"'“”]+$", "", w)
    w = re.sub(r"[,.;:]+$", "", w)          # captions drop trailing punctuation (keeps ?!)
    return w.upper() if upper else w


def chunk_words(words: list[dict], n: int, max_gap: float = 0.6) -> list[list[dict]]:
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= n or w["s"] - cur[-1]["e"] > max_gap
                    or re.search(r"[.!?]$", cur[-1]["w"])):
            chunks.append(cur); cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def _char_w(font: str) -> float:
    """Average glyph width as a fraction of font size (good enough to keep text on screen)."""
    return 0.46 if font in ("Anton", "Bebas Neue") else 0.66 if "Montserrat" in font else 0.6


def _split_lines(texts: list[str], max_chars: int) -> list[int]:
    """Indexes of words that start a new line (max 2 lines, balanced)."""
    total = sum(len(t) for t in texts) + len(texts) - 1
    if total <= max_chars or len(texts) < 2:
        return []
    best, best_k = None, 1
    for k in range(1, len(texts)):
        a = sum(len(t) for t in texts[:k]) + k - 1
        b = total - a - 1
        score = max(a, b) + (0 if a >= b else 0.5)      # slightly prefer a longer first line
        if best is None or score < best:
            best, best_k = score, k
    return [best_k]


def key_words(raw: list[str], texts: list[str], n: int = 2) -> list[int]:
    """Which words of a caption line get the accent colour: names, numbers, hype/emoji
    words, then the longest content words."""
    scored = []
    for i, (r, t) in enumerate(zip(raw, texts)):
        w = re.sub(r"[^\w']", "", r).lower()
        if not w or w in tk.STOP or len(w) < 3 and not w.isdigit():
            continue
        sc = len(w) / 10
        if w.isdigit() or re.search(r"\d", w):
            sc += 2
        if r[:1].isupper() and i > 0:                    # a name mid-sentence
            sc += 1.5
        if w in tk.EMOJI or w in tk.PROFANITY:
            sc += 1.2
        scored.append((sc, i))
    scored.sort(reverse=True)
    k = 1 if len(texts) <= 3 else n
    return sorted(i for _, i in scored[:k])


def _glow_events(style: Style, words: list[dict], clip_len: float, width: int, height: int,
                 seed: int) -> list[str]:
    """Story-edit captions: the line builds up word by word as it is spoken (layout stays
    fixed - unspoken words are drawn invisible), key words in a rotating neon colour with
    a soft glow, each new word pops in with a red/cyan chromatic split."""
    cs = style.caption
    cx, cy = width // 2, int(height * cs.y)
    pal = list(cs.palette) or ["FFE600"]
    chroma = seed % 3 != 2                      # vary the look between clips
    spacing = 3
    max_chars = max(10, int(width * 0.86 / (cs.size * (_char_w(cs.font) + 0.04))))
    out = []
    chunks = chunk_words(words, cs.words_per_chunk)
    for ci, chunk in enumerate(chunks):
        raw = [w["w"] for w in chunk]
        if style.censor:
            raw = [tk.censor(w) for w in raw]
        texts = [_esc(strip_emoji(_clean_word(w, cs.uppercase))) for w in raw]
        if not any(texts):
            continue
        breaks = _split_lines(texts, max_chars)
        keys = key_words(raw, texts)
        colour = {k: pal[(seed + ci + j) % len(pal)] for j, k in enumerate(keys)}
        c_start = chunk[0]["s"]
        c_end = min(chunk[-1]["e"] + 0.25, clip_len)
        if ci + 1 < len(chunks):
            c_end = min(c_end, chunks[ci + 1][0]["s"])
        for i in range(len(chunk)):
            a = chunk[i]["s"] if i else c_start
            b = chunk[i + 1]["s"] if i + 1 < len(chunk) else c_end
            if b - a < 0.02:
                continue
            glow, main, ghost_r, ghost_c = [], [], [], []
            for j, t in enumerate(texts):
                sep = r"\N" if j in breaks else (" " if j else "")
                col = colour.get(j, cs.color)
                if j > i:                                   # not spoken yet: invisible
                    hid = r"{\alpha&HFF&}"
                    glow.append(sep + hid + t); main.append(sep + hid + t)
                    ghost_r.append(sep + hid + t); ghost_c.append(sep + hid + t)
                    continue
                g = (r"{\3c" + _inline(col) + r"\3a&H10&}") if j in colour else r"{\3c&H000000&\3a&H60&}"
                pop = r"\alpha&HFF&\t(0,70,\alpha&H00&)" if j == i and i else r"\alpha&H00&"
                main.append(sep + r"{\c" + _inline(col) + pop + "}" + t)
                glow.append(sep + g + t)
                if j == i and chroma:
                    ghost_r.append(sep + r"{\alpha&H30&\t(0,160,\alpha&HFF&)}" + t)
                    ghost_c.append(sep + r"{\alpha&H30&\t(0,160,\alpha&HFF&)}" + t)
                else:
                    ghost_r.append(sep + r"{\alpha&HFF&}" + t); ghost_c.append(sep + r"{\alpha&HFF&}" + t)
            pop_in = (r"\fscx70\fscy70\t(0,90,\fscx104\fscy104)\t(90,150,\fscx100\fscy100)"
                      if i == 0 and cs.pop else "")
            base = rf"\an5\fsp{spacing}{pop_in}"
            out.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,"
                       + "{" + rf"{base}\pos({cx},{cy})\1a&HFF&\bord16\blur14\shad0" + "}" + "".join(glow))
            if chroma and i:
                out.append(f"Dialogue: 1,{_ts(a)},{_ts(min(b, a + 0.2))},Cap,,0,0,0,,"
                           + "{" + rf"{base}\pos({cx + 9},{cy})\c&H3030FF&\bord0\shad0\blur1" + "}"
                           + "".join(ghost_r))
                out.append(f"Dialogue: 1,{_ts(a)},{_ts(min(b, a + 0.2))},Cap,,0,0,0,,"
                           + "{" + rf"{base}\pos({cx - 9},{cy})\c&HFFE000&\bord0\shad0\blur1" + "}"
                           + "".join(ghost_c))
            out.append(f"Dialogue: 2,{_ts(a)},{_ts(b)},Cap,,0,0,0,,"
                       + "{" + rf"{base}\pos({cx},{cy})\bord3\3c&H000000&\shad2\blur0.6" + "}"
                       + "".join(main))
    return out


def label_events(labels: list[dict], width: int, height: int, seed: int = 0) -> list[str]:
    """Editor's labels like *CHAT : BUY FOR RUDY* - italic, two-tone neon with a glow."""
    out = []
    for k, lb in enumerate(labels):
        text = _esc(strip_emoji(lb["text"])).upper().strip()
        if not text:
            continue
        head, sep, rest = text.partition(":")
        c1 = _inline("FFE600")
        c2 = _inline(CaptionStyle().palette[(seed + k) % 5] if not lb.get("color") else lb["color"])
        body = (r"{\c" + c1 + "}*" + head.strip() + " : " + r"{\c" + c2 + "}" + rest.strip() + "*"
                if sep else r"{\c" + c2 + "}*" + text + "*")
        y = int(height * lb.get("y", 0.5))
        a, b = lb["start"], lb["end"]
        for layer, extra in ((9, r"\1a&HFF&\3c" + c2 + r"\3a&H40&\bord12\blur12"),
                             (10, r"\bord3\3c&H000000&\shad2")):
            out.append(f"Dialogue: {layer},{_ts(a)},{_ts(b)},Label,,0,0,0,,"
                       + "{" + rf"\an5\pos({width // 2},{y})\fad(80,120)"
                       + r"\fscx80\fscy80\t(0,100,\fscx100\fscy100)" + extra + "}" + body)
    return out


CHAT_NAME_COLOURS = ("FF6B6B", "FFD93D", "6BCB77", "4D96FF", "C77DFF", "FF9F1C", "2EC4B6", "F15BB5")


def chat_events(card: dict, width: int, height: int) -> list[str]:
    """A burst of the stream's real chat replay over the darkened frame (as in stream
    clips): messages appear one after another, newest at the bottom, names coloured."""
    a, b = card["start"], card["end"]
    msgs = card["msgs"][-11:]
    out = [f"Dialogue: 5,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
           + "{" + rf"\an7\pos(0,0)\bord0\shad0\1c&H000000&\1a&H38&\fad(60,80)\p1" + "}"
           + f"m 0 0 l {width} 0 l {width} {height} l 0 {height}" + r"{\p0}"]
    size, line_h = 58, 84
    top = int(height * 0.2)
    step = min(0.16, max(0.05, (b - a - 0.6) / max(1, len(msgs))))
    for k, (author, text) in enumerate(msgs):
        t0 = a + k * step
        y = top + k * line_h
        name = _esc(author)[:18] or "viewer"
        msg = _esc(strip_emoji(text))[:max(8, 30 - len(name))]
        col = _inline(CHAT_NAME_COLOURS[sum(map(ord, name)) % len(CHAT_NAME_COLOURS)])
        icon = (r"{\p1\1c&H0000FF&\bord0}" + "m 0 -16 l 46 -16 l 46 16 l 0 16" + r"{\1c&HFFFFFF&}m 17 -8 l 32 0 l 17 8" + r"{\p0}")
        out.append(f"Dialogue: 6,{_ts(t0)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an4\pos(60,{y})\fad(60,80)" + "}" + icon)
        out.append(f"Dialogue: 6,{_ts(t0)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an4\pos(122,{y})\fs{size}\fad(60,80)\c{col}" + "}" + name
                   + r"{\c&HFFFFFF&}  " + msg)
    return out


def _round_rect(w: int, h: int, r: int) -> str:
    return (f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} "
            f"l {r} {h} b 0 {h} 0 {h} 0 {h - r} l 0 {r} b 0 0 0 0 {r} 0")


def quote_events(quotes: list[dict], width: int, height: int) -> list[str]:
    """Viewer comments as YouTube-style comment stickers (white card, avatar, name, text,
    likes) that slide in at the moment they talk about."""
    out = []
    size, line_h, cpl = 56, 68, 24
    for k, q in enumerate(quotes):
        a, b = q["start"], q["end"]
        text = _esc(strip_emoji(q["text"])).strip()
        if not text:
            continue
        lines = _wrap(text, cpl).split(r"\N")[:3]
        w = int(min(width * 0.9, max(len(ln) for ln in lines) * size * 0.58 + 120))
        h = 84 + len(lines) * line_h + 52
        x = (width - w) // 2
        y = int(height * (0.70 if k % 2 == 0 else 0.30)) - h // 2
        mv = lambda px, py: rf"\move({px - 70},{py},{px},{py},0,140)\fad(90,160)"  # noqa: E731
        out.append(f"Dialogue: 7,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an7{mv(x, y)}\bord0\shad6\4c&H000000&\4a&H90&\1c&HFFFFFF&\p1"
                   + "}" + _round_rect(w, h, 28) + r"{\p0}")
        hue = CHAT_NAME_COLOURS[sum(map(ord, q.get("author") or "x")) % len(CHAT_NAME_COLOURS)]
        out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an7{mv(x + 28, y + 22)}\bord0\shad0\1c{_inline(hue)}\p1" + "}"
                   + "m 20 0 b 31 0 40 9 40 20 b 40 31 31 40 20 40 b 9 40 0 31 0 20 b 0 9 9 0 20 0"
                   + r"{\p0}")
        name = _esc(q.get("author") or "viewer")[:22]
        out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an7{mv(x + 82, y + 24)}\bord0\shad0\fs40\1c&H707070&" + "}"
                   + "@" + name)
        for i, ln in enumerate(lines):
            out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                       + "{" + rf"\an7{mv(x + 30, y + 80 + i * line_h)}\bord0\shad0\fs{size}"
                       + r"\1c&H101010&" + "}" + ln)
        likes = q.get("likes") or 0
        if likes:
            from .fx import short_count
            out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                       + "{" + rf"\an7{mv(x + 30, y + h - 50)}\bord0\shad0\fs38\1c&H5050E0&" + "}"
                       + f"{short_count(likes)} likes")
    return out


def tag_events(tags: list[dict], width: int, height: int) -> list[str]:
    """Small badges like a broadcast REPLAY tag (top-left, red, blinking dot)."""
    out = []
    for t in tags:
        a, b = t["start"], t["end"]
        text = _esc(t["text"]).upper()
        w = int(len(text) * 34 + 96)
        x, y = 56, int(height * 0.1)
        out.append(f"Dialogue: 7,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an7\pos({x},{y})\bord0\shad0\1c&H2020E0&\fad(80,80)\p1" + "}"
                   + _round_rect(w, 74, 14) + r"{\p0}")
        out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Chat,,0,0,0,,"
                   + "{" + rf"\an4\pos({x + 26},{y + 37})\bord0\shad0\1c&HFFFFFF&\fad(80,80)"
                   + r"\t(0,300,\alpha&HFF&)\t(300,600,\alpha&H00&)\t(600,900,\alpha&HFF&)"
                   + r"\t(900,1200,\alpha&H00&)\p1" + "}"
                   + "m 0 -12 b 7 -12 12 -7 12 0 b 12 7 7 12 0 12 b -7 12 -12 7 -12 0 b -12 -7 -7 -12 0 -12"
                   + r"{\p0}")
        out.append(f"Dialogue: 8,{_ts(a)},{_ts(b)},Label,,0,0,0,,"
                   + "{" + rf"\an4\pos({x + 52},{y + 38})\fs50\i0\bord0\shad0\fsp2\fad(80,80)" + "}"
                   + text)
    return out


def build_ass(style: Style, words: list[dict], clip_len: float, hook_text: str = "",
              width: int = config.OUT_W, height: int = config.OUT_H, *, seed: int = 0,
              labels: list[dict] | None = None,
              chat: dict | None = None, quotes: list[dict] | None = None,
              tags: list[dict] | None = None) -> tuple[str, list[dict]]:
    """ASS subtitle text + colour-emoji overlays [{png, start, end, x, y, size}].
    `labels`: editor's text labels [{text, start, end}]; `chat`: a chat-replay card
    {start, end, msgs: [(author, text)]}; `seed` varies colours/effects between clips."""
    cs, hs = style.caption, style.hook
    words = [w for w in words if renderable(w["w"])]
    overlays: list[dict] = []
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{cs.font},{cs.size},{_bgr(cs.color)},{_bgr(cs.highlight)},{_bgr(cs.outline)},"
        f"&H80000000,0,0,0,0,100,100,0,0,1,{cs.outline_px},{cs.shadow_px},5,60,60,0,1",
    ]
    if hs.box:
        lines.append(f"Style: Hook,{hs.font},{hs.size},{_bgr(hs.color)},{_bgr(hs.color)},"
                     f"{_bgr(hs.box)},{_bgr(hs.box)},0,0,0,0,100,100,0,0,3,18,0,5,80,80,0,1")
    else:
        lines.append(f"Style: Hook,{hs.font},{hs.size},{_bgr(hs.color)},{_bgr(hs.color)},"
                     f"&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,6,3,5,60,60,0,1")
    lines.append(f"Style: Label,Montserrat Black,{max(72, int(cs.size * 0.95))},&H00FFFFFF,&H00FFFFFF,"
                 "&H00000000,&H80000000,0,1,0,0,100,100,3,0,1,3,2,5,60,60,0,1")
    lines.append("Style: Chat,Montserrat ExtraBold,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
                 "0,0,0,0,100,100,0,0,1,2,0,4,40,40,0,1")
    lines += ["", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    cx, cy = width // 2, int(height * cs.y)
    hl, nc, oc = _inline(cs.highlight), _inline(cs.color), _inline(cs.outline)
    cw = _char_w(cs.font)
    chunks = [] if cs.fx == "glow" else chunk_words(words, cs.words_per_chunk)
    if cs.fx == "glow":
        lines += _glow_events(style, words, clip_len, width, height, seed)
        if style.emoji:
            for chunk in chunk_words(words, cs.words_per_chunk):
                for w in chunk:
                    e = tk.EMOJI.get(re.sub(r"[^\w']", "", w["w"].lower()))
                    png = emoji_png(e) if e else None
                    if png:
                        size = int(cs.size * 1.3)
                        overlays.append({"png": str(png), "start": round(w["s"], 3),
                                         "end": round(min(chunk[-1]["e"] + 0.25, clip_len), 3),
                                         "x": cx - size // 2, "y": int(cy - cs.size * 1.5 - size),
                                         "size": size})
                        break
    if labels:
        lines += label_events(labels, width, height, seed)
    if chat and chat.get("msgs"):
        lines += chat_events(chat, width, height)
    if quotes:
        lines += quote_events(quotes, width, height)
    if tags:
        lines += tag_events(tags, width, height)
    for ci, chunk in enumerate(chunks):
        raw = [w["w"] for w in chunk]
        if style.censor:
            raw = [tk.censor(w) for w in raw]
        texts = [_esc(strip_emoji(_clean_word(w, cs.uppercase))) for w in raw]
        if not any(texts):
            continue
        # keep long chunks on screen: shrink instead of overflowing / wrapping
        est = sum(len(t) for t in texts) * cs.size * cw + (len(texts) - 1) * cs.size * 0.3
        scale = 100 if est <= width * 0.88 or cs.words_per_chunk > 3 else max(55, int(width * 0.88 / est * 100))
        c_start = chunk[0]["s"]
        c_end = min(chunk[-1]["e"] + 0.12, clip_len)
        if ci + 1 < len(chunks):                  # never two caption chunks on screen
            c_end = min(c_end, chunks[ci + 1][0]["s"])
        if style.emoji:
            for w in chunk:
                key = re.sub(r"[^\w']", "", w["w"].lower())
                e = tk.EMOJI.get(key)
                png = emoji_png(e) if e else None
                if png:
                    size = int(cs.size * 1.25)
                    overlays.append({"png": str(png), "start": round(c_start, 3), "end": round(c_end, 3),
                                     "x": cx - size // 2, "y": int(cy - cs.size * 0.62 - size), "size": size})
                    break
        for i, w in enumerate(chunk):
            a = w["s"] if i else c_start
            b = chunk[i + 1]["s"] if i + 1 < len(chunk) else c_end
            if b <= a:
                continue
            parts = []
            for j, t in enumerate(texts):
                if j == i:
                    # Only colour changes inline: scale/reset tags here would break the
                    # line's pop animation and make words overlap.
                    if cs.highlight_box:
                        parts.append(r"{\3c" + hl + r"\c&HFFFFFF&}" + t + r"{\3c" + oc + r"\c" + nc + "}")
                    else:
                        parts.append(r"{\c" + hl + "}" + t + r"{\c" + nc + "}")
                else:
                    parts.append(t)
            sc = lambda f: int(scale * f)  # noqa: E731
            if cs.pop and i == 0:
                anim = (rf"\fscx{sc(.7)}\fscy{sc(.7)}\t(0,90,\fscx{sc(1.06)}\fscy{sc(1.06)})"
                        rf"\t(90,150,\fscx{scale}\fscy{scale})")
            else:
                anim = rf"\fscx{scale}\fscy{scale}" if scale != 100 else ""
            text = "{" + rf"\an5\pos({cx},{cy}){anim}" + "}" + " ".join(parts)
            lines.append(f"Dialogue: 1,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{text}")

    if hs.enabled and hook_text:
        emojis = find_emoji(hook_text)
        clean = strip_emoji(hook_text)
        ht = _esc(clean.upper() if hs.uppercase else clean)
        cpl = max(10, int(width * 0.86 / (hs.size * _char_w(hs.font))))
        ht = _wrap(ht, cpl)
        end = clip_len if hs.duration <= 0 else min(hs.duration, clip_len)
        hy = int(height * hs.y)
        fade = r"\fad(120,200)" if hs.duration > 0 else r"\fad(150,0)"
        lines.append(f"Dialogue: 2,{_ts(0)},{_ts(end)},Hook,,0,0,0,,"
                     + "{" + rf"\an5\pos({width // 2},{hy}){fade}" + "}" + ht)
        png = emoji_png(emojis[0]) if emojis else None
        if png and ht:
            n_lines = ht.count(r"\N") + 1
            size = int(hs.size * 1.6)
            overlays.append({"png": str(png), "start": 0.0, "end": round(end, 3),
                             "x": width // 2 - size // 2,
                             "y": int(hy + n_lines * hs.size * 0.62 + 24), "size": size})
    return "\n".join(lines) + "\n", overlays


def build_srt(words: list[dict], per_line: int = 7, censor: bool = False) -> str:
    """Plain subtitles to upload alongside the video (YouTube 'Subtitles' tab)."""
    out = []
    for i, ch in enumerate(chunk_words(words, per_line, max_gap=0.9), 1):
        a, b = ch[0]["s"], ch[-1]["e"]
        f = lambda t: f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d},{int(t * 1000 % 1000):03d}"  # noqa: E731
        text = " ".join(tk.censor(w["w"]) if censor else w["w"] for w in ch)
        out.append(f"{i}\n{f(a)} --> {f(b)}\n{text}\n")
    return "\n".join(out)


def bleep_ranges(words: list[dict]) -> list[tuple[float, float]]:
    return [(w["s"], w["e"]) for w in words if tk.is_profane(w["w"])]


def _wrap(text: str, width: int) -> str:
    words, out, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        out.append(cur)
    return r"\N".join(out[:3])
