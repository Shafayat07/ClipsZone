"""Optional: let Claude judge which candidate moments will actually go viral,
tighten the cut to clean sentence boundaries, and write the hook/title/hashtags."""
from __future__ import annotations

import json
import logging
import os
import pathlib

from . import config
from .scoring import Candidate
from .signals.transcript import text_between

log = logging.getLogger(__name__)

SYSTEM = """You are the head editor of a YouTube Shorts clipping channel with millions of subscribers.
You pick moments from long videos/streams that will perform as Shorts: a strong hook in the
first 2 seconds, one clear moment (joke, reaction, rage, fail, clutch, reveal, hot take or story
payoff), and an ending right after the payoff so viewers rewatch. Context that only makes
sense with the full video is bad. Be harsh: most candidates are average."""

SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "virality": {"type": "integer", "description": "0-100"},
                    "category": {"type": "string", "enum": ["funny", "reaction", "rage", "fail",
                                 "clutch", "wholesome", "story", "hot_take", "shock", "drama", "other"]},
                    "trim_start": {"type": "number", "description": "seconds to cut from the start (>=0)"},
                    "trim_end": {"type": "number", "description": "seconds to cut from the end (>=0)"},
                    "hook": {"type": "string", "description": "on-screen hook text, max 7 words"},
                    "title": {"type": "string", "description": "YouTube Shorts title, max 70 chars"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "virality", "category", "trim_start", "trim_end",
                             "hook", "title", "hashtags"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clips"],
    "additionalProperties": False,
}


def available() -> bool:
    """True when Claude credentials exist: ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN,
    or a profile saved by `ant auth login`."""
    if config.USE_LLM == "off":
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    if config.USE_LLM == "on" or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    cfg = pathlib.Path(os.environ.get("ANTHROPIC_CONFIG_DIR", pathlib.Path.home() / ".config" / "anthropic"))
    return cfg.is_dir() and any(cfg.iterdir())


def _fmt_words(words: list[dict], a: float, b: float) -> str:
    """Transcript with a timestamp every ~5 seconds, relative to clip start."""
    out, last = [], -10.0
    for w in words:
        if a <= w["s"] < b:
            if w["s"] - last >= 5:
                out.append(f"[{w['s'] - a:.0f}s]")
                last = w["s"]
            out.append(w["w"])
    return " ".join(out)


def rerank(cands: list[Candidate], words: list[dict], video_title: str, channel: str,
           style_name: str, min_len: float) -> list[Candidate]:
    import anthropic

    if not cands or not words:
        return cands
    blocks = []
    for i, c in enumerate(cands):
        signals = ", ".join(f"{k}={v:.2f}" for k, v in c.reasons.items())
        blocks.append(
            f"<candidate id=\"{i}\" length=\"{c.length:.0f}s\" peak_at=\"{c.peak - c.start:.0f}s\" "
            f"signals=\"{signals}\">\n{_fmt_words(words, c.start, c.end)}\n</candidate>")
    prompt = (
        f"Source video: \"{video_title}\" by {channel or 'unknown'}. Edit style: {style_name}.\n"
        f"Signals are 0-1 engagement measures (heatmap = YouTube most-replayed, chat = live chat "
        f"hype, audio = loud/excited moments, language = reaction words).\n\n"
        + "\n\n".join(blocks)
        + f"\n\nScore every candidate. Suggest trims so the clip starts on the hook and ends right "
          f"after the payoff, keeping each clip at least {min_len:.0f}s long. Hooks are short, "
          f"punchy, curiosity-driven (no clickbait lies), in the video's language.")

    client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        log.warning("Claude: authentication failed - skipping AI ranking")
        return cands
    except anthropic.RateLimitError:
        log.warning("Claude: rate limited - skipping AI ranking")
        return cands
    except anthropic.APIStatusError as e:
        log.warning("Claude API error %s: %s", e.status_code, e.message)
        return cands
    except anthropic.APIConnectionError:
        log.warning("Claude: network error - skipping AI ranking")
        return cands

    if resp.stop_reason in ("refusal", "max_tokens"):
        log.warning("Claude stopped with %s - keeping heuristic ranking", resp.stop_reason)
        return cands
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return cands
    for item in data.get("clips", []):
        i = item.get("id")
        if not isinstance(i, int) or not 0 <= i < len(cands):
            continue
        c = cands[i]
        ts, te = max(0.0, float(item["trim_start"])), max(0.0, float(item["trim_end"]))
        if c.length - ts - te >= min_len * 0.8:
            c.start, c.end = round(c.start + ts, 2), round(c.end - te, 2)
        c.ai_score = float(item["virality"])
        c.category = item["category"]
        c.hook = item["hook"].strip()
        c.title = item["title"].strip()
        c.hashtags = [h if h.startswith("#") else "#" + h for h in item["hashtags"]][:6]
    # Blend: AI judgement dominates, signals break ties.
    for c in cands:
        if c.ai_score is not None:
            c.score = round(0.7 * c.ai_score + 0.3 * c.score, 1)
    cands.sort(key=lambda c: c.score, reverse=True)
    return cands


def heuristic_text(c: Candidate, words: list[dict], video_title: str) -> None:
    """Hook/title without an LLM: use the strongest line near the peak."""
    from .signals.transcript import HOOK_WORDS
    if not c.hook:
        line = text_between(words, c.peak - 2.5, c.peak + 1.5).strip()
        toks = line.split()
        if toks:
            c.hook = " ".join(toks[:6]).strip(",.") + ("..." if len(toks) > 6 else "")
        else:
            c.hook = "WAIT FOR IT..."
        low = text_between(words, c.start, c.end).lower()
        if any(k in low for k in ("haha", "lmao", "laugh", "lol")):
            c.category = c.category or "funny"
    if not c.title:
        base = video_title.split("|")[0].split(" - ")[0].strip()
        c.title = (c.hook.rstrip(".") + " 😂" if c.category == "funny" else c.hook.rstrip("."))[:60]
        if base:
            c.title = f"{c.title} | {base}"[:95]
    if not c.hashtags:
        c.hashtags = ["#shorts", "#clips", "#viral"]
