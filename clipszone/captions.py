"""Animated word-by-word captions (ASS subtitles) - the "Hormozi / MrBeast" look.

Each chunk of N words pops in; the word currently being spoken is recoloured
(and optionally boxed), exactly like CapCut/Submagic auto-captions.
"""
from __future__ import annotations

import re

from . import config
from . import textkit as tk
from .emoji import emoji_png, find_emoji, strip_emoji
from .styles import Style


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


def build_ass(style: Style, words: list[dict], clip_len: float, hook_text: str = "",
              width: int = config.OUT_W, height: int = config.OUT_H) -> tuple[str, list[dict]]:
    """ASS subtitle text + colour-emoji overlays [{png, start, end, x, y, size}]."""
    cs, hs = style.caption, style.hook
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
    lines += ["", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    cx, cy = width // 2, int(height * cs.y)
    hl, nc, oc = _inline(cs.highlight), _inline(cs.color), _inline(cs.outline)
    cw = _char_w(cs.font)
    chunks = chunk_words(words, cs.words_per_chunk)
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
