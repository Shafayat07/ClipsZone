"""Optional original voiceover: a short spoken hook / context / payoff over the clip.

Off by default. Turn it on with `--voiceover kokoro|piper|auto` (CLI), the `voiceover`
job option, or `"voiceover": "kokoro"` in a channel profile. The clip's own audio is ducked
while the voice speaks. Everything runs locally and free:

* Kokoro (82M, Apache-2.0) through `kokoro-onnx`:
      pip install kokoro-onnx
  and put `kokoro-v1.0.int8.onnx` (or kokoro-v1.0.onnx) + `voices-v1.0.bin` from
  https://github.com/thewh1teagle/kokoro-onnx/releases (model-files-v1.0) in assets/voices/.
* Piper (MIT) through `piper-tts`:
      pip install piper-tts
  and put a voice (`en_US-ryan-high.onnx` + its `.onnx.json`) in assets/voices/, or point
  CLIPSZONE_PIPER_MODEL at one.

"auto" uses Kokoro if it's installed, else Piper. If neither works the clip renders
without a voiceover and the job gets a warning; it never calls a paid API.

The script is written by the local judge from what is in the clip (creator, topic, hook,
category). Lines can be replaced per clip by re-rendering with `vo_lines`.
"""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import wave

import numpy as np

from . import config

log = logging.getLogger(__name__)

ENGINES = ("kokoro", "piper", "auto")

# One line each: said over the opening, after the set-up starts, and right before the payoff.
SCRIPTS = {
    "funny": {"hook": ["Bro was not ready for this.", "I can't stop watching this.",
                       "This is the funniest thing you'll see today."],
              "payoff": ["And then this happened.", "Watch his face.", "Wait for it."]},
    "rage": {"hook": ["He completely lost it.", "This is where it all went wrong."],
             "payoff": ["And then he snapped.", "Here it comes."]},
    "shock": {"hook": ["Nobody expected this.", "Wait, what just happened?"],
              "payoff": ["And then this.", "Look closely."]},
    "clutch": {"hook": ["This should not have been possible.", "Watch this play."],
               "payoff": ["And then he did this.", "Watch the timing."]},
    "story": {"hook": ["You need to hear this story.", "This story gets crazy."],
              "payoff": ["And here's the best part.", "Listen to this."]},
    "hot_take": {"hook": ["Nobody is talking about this.", "This take is wild."],
                 "payoff": ["Listen to what he says next.", "And then he said this."]},
    "wholesome": {"hook": ["This is so wholesome.", "This made my whole day."],
                  "payoff": ["Watch his reaction.", "This part gets me."]},
    "other": {"hook": ["Wait, what just happened?", "You have to see this.",
                       "Nobody saw this coming."],
              "payoff": ["And then this happened.", "Watch closely.", "Wait for it."]},
}
CONTEXT = {
    "with_both": ["So {name} was {topic}.", "Okay, so {name} is {topic}."],
    "with_name": ["So {name} was live.", "Okay, so {name} was just chilling."],
    "with_topic": ["So this is {topic}.", "Okay, so this is from {topic}."],
    "none": ["Okay, so here's what happened.", "So here's the setup."],
}


def _pick(options: list[str], seed: str) -> str:
    return options[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(options)]


def write_script(category: str, name: str, topic: str, seed: str) -> dict:
    """{"hook", "context", "payoff"} lines for one clip (deterministic per clip)."""
    s = SCRIPTS.get(category) or SCRIPTS["other"]
    key = ("with_both" if name and topic else "with_name" if name
           else "with_topic" if topic else "none")
    return {"hook": _pick(s["hook"], seed + "h"),
            "context": _pick(CONTEXT[key], seed + "c").format(name=name, topic=topic),
            "payoff": _pick(s["payoff"], seed + "p")}


# ------------------------------------------------------------------------- engines
def voices_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("CLIPSZONE_VOICES", config.ASSETS_DIR / "voices"))


def _kokoro_files() -> tuple[pathlib.Path, pathlib.Path] | None:
    d = voices_dir()
    models = sorted(d.glob("kokoro*.onnx"), key=lambda p: ("int8" not in p.name, p.name))
    banks = sorted(d.glob("voices*.bin"))
    return (models[0], banks[0]) if models and banks else None


def _piper_model() -> pathlib.Path | None:
    env = os.environ.get("CLIPSZONE_PIPER_MODEL")
    if env:
        return pathlib.Path(env) if pathlib.Path(env).exists() else None
    ms = [p for p in sorted(voices_dir().glob("*.onnx")) if not p.name.startswith("kokoro")]
    return ms[0] if ms else None


def _piper_cmd() -> list[str] | None:
    exe = shutil.which("piper")
    if exe:
        return [exe]
    if importlib.util.find_spec("piper") is not None:
        return [sys.executable, "-m", "piper"]
    return None


def status() -> dict:
    """What each engine needs, for the UI / CLI: {"kokoro": "ready" | reason, ...}."""
    out = {}
    if importlib.util.find_spec("kokoro_onnx") is None:
        out["kokoro"] = "not installed (pip install kokoro-onnx)"
    elif _kokoro_files() is None:
        out["kokoro"] = f"model missing: put kokoro-v1.0*.onnx + voices-v1.0.bin in {voices_dir()}"
    else:
        out["kokoro"] = "ready"
    if _piper_cmd() is None:
        out["piper"] = "not installed (pip install piper-tts)"
    elif _piper_model() is None:
        out["piper"] = f"voice missing: put a Piper voice .onnx (+ .onnx.json) in {voices_dir()}"
    else:
        out["piper"] = "ready"
    return out


def resolve(engine: str) -> str | None:
    """The engine to use, or None if it (or, for auto, every engine) isn't ready."""
    st = status()
    if engine == "auto":
        return next((e for e in ("kokoro", "piper") if st[e] == "ready"), None)
    return engine if st.get(engine) == "ready" else None


_kokoro = None


def _write_wav(path: pathlib.Path, samples: np.ndarray, sr: int) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def wav_duration(path: pathlib.Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def synth(text: str, out: pathlib.Path, engine: str, voice: str = "", speed: float = 1.1) -> float:
    """Speak `text` into a WAV file and return its length in seconds."""
    global _kokoro
    if engine == "kokoro":
        from kokoro_onnx import Kokoro
        if _kokoro is None:
            model, bank = _kokoro_files()
            _kokoro = Kokoro(str(model), str(bank))
        samples, sr = _kokoro.create(text, voice=voice or "am_adam", speed=speed, lang="en-us")
        _write_wav(out, np.asarray(samples, dtype=np.float32), sr)
    elif engine == "piper":
        cmd = _piper_cmd() + ["-m", str(_piper_model()), "-f", str(out),
                              "--length-scale", f"{1 / max(speed, 0.5):.3f}"]
        if voice:
            cmd += ["-s", voice]
        subprocess.run(cmd, input=text, text=True, capture_output=True, check=True, timeout=120)
    else:
        raise ValueError(f"unknown TTS engine {engine!r}")
    return wav_duration(out)


# ------------------------------------------------------------------------- placing
def place(lines: dict, durs: dict, out_dur: float, teaser_len: float, payoff_at: float | None,
          gap: float = 0.25) -> list[tuple[str, float]]:
    """Output-time start of each line, dropping any that would overlap or run off the end.
    hook: over the opening.  context: after the rewind (hook-first) or after the hook.
    payoff: ends just before the payoff moment (or the loop point in hook-first)."""
    placed: list[tuple[str, float]] = []
    busy_until = 0.0
    hook_at = 0.15
    plan = [("hook", hook_at)]
    ctx = max(teaser_len + 0.15, hook_at + durs.get("hook", 0) + gap) if "hook" in lines else 0.15
    plan.append(("context", ctx))
    end_target = (out_dur - 0.2) if teaser_len else (payoff_at if payoff_at else out_dur - 0.5)
    plan.append(("payoff", end_target - durs.get("payoff", 0) - 0.1))
    for key, at in plan:
        if key not in lines or key not in durs or not lines[key]:
            continue
        at = max(at, busy_until + gap if placed else at)
        if at + durs[key] > out_dur - 0.05:
            continue
        placed.append((key, round(at, 3)))
        busy_until = at + durs[key]
    return placed
