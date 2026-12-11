"""Speech-to-text with word timings + "viral language" scoring.

Uses faster-whisper locally. If Whisper is unavailable, the pipeline falls back to
YouTube's automatic captions (json3), which also carry word timings.
"""
from __future__ import annotations

import pathlib
import re

import numpy as np

from .. import config
from . import gaussian_bumps

_model = None

# Phrases that tend to mark a reaction / punchline / story beat in clips.
HOOK_WORDS = {
    # shock / disbelief
    "no way": 3, "what the": 3, "oh my god": 3, "oh my gosh": 2, "are you serious": 3,
    "bro": 1.5, "bruh": 2, "dude": 1, "wait": 1.5, "hold on": 2, "what": 1,
    "yo": 1, "nah": 1.5, "holy": 2, "insane": 2, "crazy": 2, "unbelievable": 2,
    "i can't": 2, "stop": 1.5, "shut up": 2, "let's go": 3, "lets go": 3,
    # laughter / funny
    "haha": 3, "hahaha": 3, "lol": 2, "lmao": 3, "laughing": 3, "[laughter]": 4,
    "(laughs)": 4, "dead": 1.5, "crying": 1.5,
    # story / reveal / value
    "the truth is": 2, "nobody talks about": 3, "secret": 2, "never": 1,
    "the reason": 1.5, "here's why": 2, "i'm telling you": 2, "listen": 1,
    "million": 1.5, "money": 1, "fight": 1.5, "kill": 1, "died": 1.5,
}


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        device = config.WHISPER_DEVICE
        compute = "int8" if device in ("cpu", "auto") else "float16"
        _model = WhisperModel(config.WHISPER_MODEL, device=device, compute_type=compute)
    return _model


def transcribe(path: pathlib.Path, start: float = 0, end: float | None = None,
               language: str | None = None) -> list[dict]:
    """Return [{'w': word, 's': start, 'e': end}] in source-time seconds.

    Only the [start, end] window is decoded, so clipping a 6-hour stream only
    transcribes the candidate moments, not the whole thing."""
    if config.WHISPER_MODEL == "off":
        raise RuntimeError("Whisper disabled")
    import subprocess

    import numpy as np
    model = _get_model()
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-t", f"{end - start:.3f}"]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    segments, _ = model.transcribe(audio, word_timestamps=True, vad_filter=True,
                                   language=language)
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"w": w.word.strip(), "s": float(w.start) + start,
                          "e": float(w.end) + start})
    return [w for w in words if w["w"]]


def sentences(words: list[dict], gap: float = 0.7) -> list[tuple[float, float, str]]:
    """Group words into sentence-ish spans using punctuation and pauses."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end_punct = re.search(r"[.!?]$", w["w"])
        pause = nxt is not None and nxt["s"] - w["e"] > gap
        if end_punct or pause or nxt is None:
            out.append((cur[0]["s"], cur[-1]["e"], " ".join(x["w"] for x in cur)))
            cur = []
    return out


def text_between(words: list[dict], a: float, b: float) -> str:
    return " ".join(w["w"] for w in words if a <= w["s"] < b)


def language_curve(words: list[dict], n: int) -> np.ndarray | None:
    if len(words) < 10:
        return None
    times, weights = [], []
    lowered = [w["w"].lower().strip(",.!?\"'") for w in words]
    for i in range(len(words)):
        for span in (1, 2, 3, 4):
            phrase = " ".join(lowered[i:i + span])
            if phrase in HOOK_WORDS:
                times.append(words[i]["s"])
                weights.append(HOOK_WORDS[phrase])
        raw = words[i]["w"]
        if raw.endswith("!") or raw.endswith("?!"):
            times.append(words[i]["s"]); weights.append(1.0)
        if raw.isupper() and len(raw) > 2:
            times.append(words[i]["s"]); weights.append(0.7)
    curve = gaussian_bumps(n, times, weights, sigma=3)
    # speaking rate: rapid speech = energy
    rate = np.zeros(n)
    for w in words:
        i = int(w["s"])
        if 0 <= i < n:
            rate[i] += 1
    rate = np.convolve(rate, np.ones(5) / 5, mode="same")
    return curve + 0.15 * rate
