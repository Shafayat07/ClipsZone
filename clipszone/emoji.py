"""Colour emoji support: find emoji in text and map them to bundled PNG images."""
from __future__ import annotations

import pathlib
import re

from . import config

EMOJI_RE = re.compile(
    "(?:[\U0001F1E6-\U0001F1FF]{2})|"
    "(?:[\U0001F300-\U0001FAFF☀-➿⭐⭕⌚-⏿]"
    "(?:️)?(?:‍[\U0001F300-\U0001FAFF☀-➿](?:️)?)*)")


def find_emoji(text: str) -> list[str]:
    return EMOJI_RE.findall(text or "")


def strip_emoji(text: str) -> str:
    return re.sub(r"\s{2,}", " ", EMOJI_RE.sub("", text or "").replace("️", "")).strip()


def emoji_code(e: str) -> str:
    cps = [f"{ord(ch):x}" for ch in e]
    if "200d" not in cps:
        cps = [c for c in cps if c != "fe0f"]
    return "-".join(cps)


def emoji_png(e: str) -> pathlib.Path | None:
    p = config.ASSETS_DIR / "emoji" / f"{emoji_code(e)}.png"
    return p if p.exists() else None
