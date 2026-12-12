"""Synthesised, copyright-free sound effects (whoosh transition, bass boom)."""
from __future__ import annotations

import wave

import numpy as np

from . import config

SR = 44100


def _write(path, x: np.ndarray) -> None:
    x = np.clip(x / (np.abs(x).max() + 1e-9) * 0.9, -1, 1)
    data = (np.stack([x, x], axis=1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(data.tobytes())


def whoosh(dur: float = 0.55) -> np.ndarray:
    n = int(SR * dur)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n)
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    # band-pass sweep approximated by shaping the spectrum around a moving centre
    out = np.zeros(n)
    steps = 12
    for k in range(steps):
        c = 300 * (12 ** (k / (steps - 1)))
        band = np.exp(-0.5 * ((freqs - c) / (c * 0.5)) ** 2)
        seg = np.fft.irfft(spec * band, n)
        win = np.zeros(n)
        a, b = int(n * k / steps), int(n * (k + 1) / steps)
        win[a:b] = 1
        out += seg * np.convolve(win, np.hanning(n // 6) / (n // 12), mode="same")
    env = np.sin(np.linspace(0, np.pi, n)) ** 1.5
    return out * env


def boom(dur: float = 1.1) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 4) + 38
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) * np.exp(-t * 3.2)
    click = np.random.default_rng(3).standard_normal(n) * np.exp(-t * 90) * 0.5
    x = body + click
    return np.tanh(x * 2.2)


def rewind(dur: float = 0.7) -> np.ndarray:
    """Tape-rewind chirps for the instant replay."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k in range(7):
        t0 = k * dur / 7
        m = (t >= t0) & (t < t0 + dur / 9)
        tt = t[m] - t0
        f = 2400 - 1600 * tt / (dur / 9)
        out[m] += np.sin(2 * np.pi * np.cumsum(f) / SR) * np.hanning(m.sum())
    noise = np.random.default_rng(5).standard_normal(n) * 0.15
    return out + noise * np.sin(np.linspace(0, np.pi, n))


def pop(dur: float = 0.18) -> np.ndarray:
    """Short bubbly pop for stickers / comment bubbles."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 380 + 900 * np.exp(-t * 40)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28)


def _tone(f, n, kind="saw"):
    ph = np.cumsum(np.broadcast_to(np.asarray(f, float), (n,))) / SR
    if kind == "square":
        return np.sign(np.sin(2 * np.pi * ph))
    if kind == "sine":
        return np.sin(2 * np.pi * ph)
    return 2 * (ph % 1) - 1


def _lp(x: np.ndarray, hi: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(X / np.sqrt(1 + (f / hi) ** 4), len(x))


def record_scratch(dur: float = 0.55) -> np.ndarray:
    """Vinyl scratch: noise through a fast back-and-forth pitch sweep (the 'wait, what?' stop)."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    rate = 1 + 0.9 * np.sin(2 * np.pi * 7 * t)                 # hand moving the record
    f = 300 + 1500 * np.abs(rate)
    x = _tone(f, n, "saw") * 0.5 + np.random.default_rng(13).standard_normal(n) * 0.4
    x = _lp(x, 3000) * np.sin(np.linspace(0, np.pi, n)) ** 0.6
    return x * (np.abs(np.sin(2 * np.pi * 7 * t)) ** 0.4)


def sad_trombone(dur: float = 2.1) -> np.ndarray:
    """'Wah wah wah wahhh': four falling notes, the last one with vibrato."""
    notes = [(311.1, 0.38), (293.7, 0.38), (277.2, 0.38), (261.6, 0.96)]
    out = []
    for i, (f, d) in enumerate(notes):
        n = int(SR * d)
        t = np.arange(n) / SR
        fr = f * (1 + (0.012 * np.sin(2 * np.pi * 5.5 * t) if i == 3 else 0))
        fr = fr * (1 - 0.03 * (t / d) if i == 3 else 1)
        x = _tone(fr, n, "saw") * 0.6 + _tone(fr, n, "square") * 0.25
        env = np.minimum(1, t / 0.04) * np.minimum(1, (d - t) / 0.08)
        out.append(_lp(x, 1400) * env)
    return np.concatenate(out)


def airhorn(dur: float = 1.0) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    x = sum(_tone(f * (1 + 0.004 * np.sin(2 * np.pi * 6 * t)), n, "saw") for f in (466, 470, 554))
    env = np.minimum(1, t / 0.02) * np.where(t < 0.22, 1, np.where(t < 0.3, 0.35, 1)) * np.minimum(1, (dur - t) / 0.1)
    return np.tanh(_lp(x, 4000) * env * 1.5)


def boing(dur: float = 0.6) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 180 + 260 * np.exp(-t * 6) * (1 + 0.5 * np.sin(2 * np.pi * 18 * t))
    return _tone(f, n, "sine") * np.exp(-t * 5)


def riser(dur: float = 1.6) -> np.ndarray:
    """Tension riser into the big moment: noise + tone sweeping up."""
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 200 * (12 ** (t / dur))
    x = _tone(f, n, "saw") * 0.3 + np.random.default_rng(17).standard_normal(n) * 0.5
    return _lp(x, 6000) * (t / dur) ** 2


def dun(dur: float = 1.9) -> np.ndarray:
    """'Dun dun dunnn' - three low brass hits for a shocking reveal."""
    out = np.zeros(int(SR * dur))
    for k, (f, at, d) in enumerate([(146.8, 0.0, 0.3), (138.6, 0.38, 0.3), (110.0, 0.76, 1.1)]):
        n = int(SR * d)
        t = np.arange(n) / SR
        x = sum(_tone(f * m, n, "saw") / m for m in (1, 2, 1.5))
        x = _lp(x, 900) * np.minimum(1, t / 0.02) * np.exp(-t * (1.5 if k == 2 else 4))
        i = int(at * SR)
        out[i:i + n] += x[: len(out) - i]
    return np.tanh(out * 1.4)


SOUNDS = {"whoosh": whoosh, "boom": boom, "rewind": rewind, "pop": pop,
          "scratch": record_scratch, "trombone": sad_trombone, "airhorn": airhorn,
          "boing": boing, "riser": riser, "dun": dun}
USER_EXT = (".wav", ".mp3", ".ogg", ".m4a", ".flac")


def ensure_sfx() -> dict[str, str]:
    """Paths of the sound effects. A file of the same name in your sfx/ folder (e.g.
    sfx/boom.mp3 = your vine boom) is used instead of the synthesised one."""
    paths = {}
    for name, make in SOUNDS.items():
        own = next((config.USER_SFX_DIR / f"{name}{e}" for e in USER_EXT
                    if (config.USER_SFX_DIR / f"{name}{e}").is_file()), None)
        if own:
            paths[name] = str(own)
            continue
        p = config.SFX_DIR / f"{name}.wav"
        if not p.exists():
            _write(p, make())
        paths[name] = str(p)
    return paths
