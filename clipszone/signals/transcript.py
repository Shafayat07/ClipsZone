"""Speech-to-text with word timings + "viral language" scoring.

Uses faster-whisper locally. If Whisper is unavailable, the pipeline falls back to
YouTube's automatic captions (json3), which also carry word timings.
"""
from __future__ import annotations

import logging
import pathlib
import re

import numpy as np

from .. import config
from . import gaussian_bumps

_model = None

log = logging.getLogger(__name__)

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


_models: dict = {}


def _get_model(name: str | None = None):
    """The faster-whisper model `name` (default config.WHISPER_MODEL), loaded once."""
    global _model
    name = name or config.WHISPER_MODEL
    if name == config.WHISPER_MODEL and _model is not None:
        return _model
    if name not in _models:
        from faster_whisper import WhisperModel
        device = config.WHISPER_DEVICE
        compute = "int8" if device in ("cpu", "auto") else "float16"
        _models[name] = WhisperModel(name, device=device, compute_type=compute)
    if name == config.WHISPER_MODEL:
        _model = _models[name]
    return _models[name]


# Languages Whisper writes without spaces between words. When it wrongly detects one of
# these (an English streamer with Chinese crowd noise), English words come back as broken
# sub-word pieces ("O" "NE"), which ruined captions.
NO_SPACE_LANGS = {"zh", "ja", "ko", "th", "lo", "km", "my", "yue", "bo"}
last_language: str | None = None      # language of the latest transcription (job hint)


def _latin_share(text: str) -> float:
    letters = [ch for ch in text if ch.isalpha()]
    return sum(ch.isascii() for ch in letters) / len(letters) if letters else 0.0


MIN_WORD_PROB = 0.3          # drop words Whisper is guessing (crowd noise, other languages)


def lock_language(detected: str | None, hint: str | None) -> str | None:
    """The language to keep for the rest of a video. A no-space language (zh, ja, ...) is
    only kept when the video itself is in one; otherwise one window of foreign crowd
    speech would turn every later window into broken captions."""
    if detected in NO_SPACE_LANGS and (hint is None or hint not in NO_SPACE_LANGS):
        return None
    return detected


def keep_piece(prob: float | None, seg_no_speech: float, seg_logprob: float) -> bool:
    if seg_no_speech > 0.6 and seg_logprob < -0.8:
        return False
    return prob is None or prob >= MIN_WORD_PROB


def merge_tokens(raw: list[tuple]) -> list[dict]:
    """Whisper word pieces -> words. A piece with no leading space continues the previous
    word (whisper marks word starts with a space); CJK characters stay separate.
    Pieces are (text, start, end) or (text, start, end, probability); a word keeps the
    lowest probability of its pieces as "p"."""
    out: list[dict] = []
    for piece in raw:
        text, s, e = piece[:3]
        prob = piece[3] if len(piece) > 3 else None
        core = text.strip()
        if not core:
            continue
        glue = (out and not text[:1].isspace() and core[0].isascii()
                and out[-1]["w"][-1:].isascii() and not out[-1]["w"].endswith((".", "!", "?")))
        if glue or (out and core in {"'s", "'t", "'re", "'m", "'ll", "'ve", "'d", "n't"}):
            out[-1]["w"] += core
            out[-1]["e"] = e
            if prob is not None:
                out[-1]["p"] = round(min(out[-1].get("p", 1.0), prob), 3)
        else:
            out.append({"w": core, "s": s, "e": e})
            if prob is not None:
                out[-1]["p"] = round(prob, 3)
    return out


# Real English words of one or two letters. Whisper forced to write English over speech in
# another language (or crowd noise) produces fragments like "NE", "CO", "IC", "TU", "KA".
SHORT_WORDS = set("""a i o ok oh no so to go do me my we he it is in on at an as be by if of or
up us am hi ya yo uh um ah eh ha lo ye ay aw ew mm hm yeah""".split())


def speech_quality(words: list[dict]) -> dict:
    """How far the transcript of a stretch can be trusted:
    {"n": words, "p": mean word probability (1.0 if unknown), "junk": share of fragments}."""
    if not words:
        return {"n": 0, "p": 1.0, "junk": 0.0}
    probs = [w["p"] for w in words if w.get("p") is not None]
    cores = [re.sub(r"[^a-z]", "", w["w"].lower()) for w in words]
    latin = [x for x in cores if x]
    junk = sum(1 for x in latin if len(x) <= 2 and x not in SHORT_WORDS)
    return {"n": len(words), "p": round(sum(probs) / len(probs), 3) if probs else 1.0,
            "junk": round(junk / len(latin), 3) if latin else 0.0}


def reliable(words: list[dict], min_words: int = 5) -> bool:
    """True when the words are real speech worth captioning and quoting: enough of them,
    confidently recognised, not a stream of fragments."""
    q = speech_quality(words)
    return q["n"] >= min_words and q["p"] >= 0.6 and q["junk"] <= 0.25


def transcribe(path: pathlib.Path, start: float = 0, end: float | None = None,
               language: str | None = None, hint: str | None = None,
               model: str | None = None) -> list[dict]:
    """Return [{'w': word, 's': start, 'e': end}] in source-time seconds.

    Only the [start, end] window is decoded, so clipping a 6-hour stream only
    transcribes the candidate moments, not the whole thing. `hint` is the video's
    language from its metadata; it's used when Whisper's own detection looks wrong.
    `model` picks a different Whisper size (e.g. "base" to screen candidates cheaply)."""
    global last_language
    if config.WHISPER_MODEL == "off":
        raise RuntimeError("Whisper disabled")
    import subprocess

    import numpy as np
    model = _get_model() if not model or model == config.WHISPER_MODEL else _get_model(model)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-t", f"{end - start:.3f}"]
    cmd += ["-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0

    def run(lang: str | None):
        segments, info = model.transcribe(audio, word_timestamps=True, vad_filter=True, language=lang)
        pieces = [(w.word, float(w.start) + start, float(w.end) + start,
                   1.0 if getattr(w, "probability", None) is None else float(w.probability))
                  for seg in segments for w in (seg.words or [])
                  if keep_piece(getattr(w, "probability", None),
                                float(getattr(seg, "no_speech_prob", 0.0) or 0.0),
                                float(getattr(seg, "avg_logprob", 0.0) or 0.0))]
        return pieces, getattr(info, "language", lang)

    pieces, lang = run(language)
    text = "".join(p[0] for p in pieces)
    wrong = lang in NO_SPACE_LANGS and (_latin_share(text) > 0.5
                                        or (hint and hint not in NO_SPACE_LANGS))
    if language is None and wrong:
        # Detected e.g. Chinese but the words are mostly Latin letters: redo it properly.
        retry = hint if hint and hint not in NO_SPACE_LANGS else "en"
        log.info("Whisper detected %s but heard Latin text; re-transcribing as %s", lang, retry)
        pieces, lang = run(retry)
    last_language = lang
    return merge_tokens(pieces)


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
