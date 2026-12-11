"""Animated word-by-word captions (ASS subtitles) - the "Hormozi / MrBeast" look.

Each chunk of N words pops in; the word currently being spoken is recoloured
(and optionally boxed), exactly like CapCut/Submagic auto-captions.
"""
from __future__ import annotations

import re

from . import config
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


def build_ass(style: Style, words: list[dict], clip_len: float, hook_text: str = "",
              width: int = config.OUT_W, height: int = config.OUT_H) -> str:
    cs, hs = style.caption, style.hook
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
    for chunk in chunk_words(words, cs.words_per_chunk):
        texts = [_esc(_clean_word(w["w"], cs.uppercase)) for w in chunk]
        if not any(texts):
            continue
        c_start = chunk[0]["s"]
        c_end = min(chunk[-1]["e"] + 0.12, clip_len)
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
            anim = r"\fscx70\fscy70\t(0,90,\fscx106\fscy106)\t(90,150,\fscx100\fscy100)" \
                if (cs.pop and i == 0) else ""
            text = "{" + rf"\an5\pos({cx},{cy}){anim}" + "}" + " ".join(parts)
            lines.append(f"Dialogue: 1,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{text}")

    if hs.enabled and hook_text:
        ht = _esc(hook_text.upper() if hs.uppercase else hook_text)
        ht = _wrap(ht, max(10, int(width * 0.86 / (hs.size * (0.45 if hs.font in ('Anton', 'Bebas Neue') else 0.62)))))
        end = clip_len if hs.duration <= 0 else min(hs.duration, clip_len)
        hy = int(height * hs.y)
        fade = r"\fad(120,200)" if hs.duration > 0 else r"\fad(150,0)"
        lines.append(f"Dialogue: 2,{_ts(0)},{_ts(end)},Hook,,0,0,0,,"
                     + "{" + rf"\an5\pos({width // 2},{hy}){fade}" + "}" + ht)
    return "\n".join(lines) + "\n"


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
