"""Original, copyright-free music beds, synthesised locally with numpy.

When a mood folder in music/ has no tracks of your own, ClipsZone writes its own track for
that mood instead of rendering without music. Everything here is generated from scratch
(oscillators, noise and envelopes), so there is nothing to license and nothing for
Content ID to match.

Moods: phonk (drift phonk: pitched cowbell melody, sliding 808, half-time drums),
hype (trap: fast hats, 808, claps), sad (piano + strings pad), funny (pizzicato, oom-pah
bass, woodblock), epic (taiko, strings, brass stabs), chill (lo-fi: rhodes 7th chords, swung
drums, vinyl crackle) and suspense (drone, heartbeat, ticking clock).

Each mood has a few variants (key, progression, melody and tempo come from the variant
number), the track is a whole number of bars so it loops cleanly, and the beat grid is
known exactly, so beat edits cut on the real beat.
"""
from __future__ import annotations

import pathlib
import subprocess
import wave
from dataclasses import dataclass

import numpy as np

from . import config

SR = 32000
VERSION = 1
VARIANTS = 4
MOODS = ("phonk", "hype", "sad", "funny", "epic", "chill", "suspense", "funk")


@dataclass
class Generated:
    path: pathlib.Path
    mood: str
    variant: int
    bpm: float
    bars: int

    @property
    def beats(self) -> list[float]:
        step = 60.0 / self.bpm
        return [i * step for i in range(self.bars * 4)]


# ------------------------------------------------------------------ building blocks
def _n(sec: float) -> int:
    return max(1, int(sec * SR))


def _t(n: int) -> np.ndarray:
    return np.arange(n) / SR


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _osc(kind: str, f, n: int) -> np.ndarray:
    f = np.broadcast_to(np.asarray(f, float), (n,))
    ph = np.cumsum(f) / SR
    if kind == "sine":
        return np.sin(2 * np.pi * ph)
    if kind == "square":
        return np.sign(np.sin(2 * np.pi * ph)) * 0.6
    if kind == "tri":
        return 2 * np.abs(2 * (ph % 1) - 1) - 1
    return 2 * (ph % 1) - 1                       # saw


def _filter(x: np.ndarray, lo: float | None = None, hi: float | None = None, order: int = 2) -> np.ndarray:
    """Smooth band filter in the frequency domain (lo = high-pass corner, hi = low-pass corner)."""
    if len(x) < 8:
        return x
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR) + 1e-6
    g = np.ones_like(f)
    if hi:
        g /= np.sqrt(1 + (f / hi) ** (2 * order))
    if lo:
        g /= np.sqrt(1 + (lo / f) ** (2 * order))
    return np.fft.irfft(X * g, len(x))


def _env(n: int, a: float = 0.005, decay: float = 0.0, release: float = 0.02) -> np.ndarray:
    t = _t(n)
    e = np.minimum(1.0, t / max(a, 1e-4))
    if decay:
        e = e * np.exp(-t * decay)
    r = _n(release)
    if r < n:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def _add(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(at * SR)
    if i >= len(buf) or i + len(sig) <= 0:
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i] * gain


def _reverb(x: np.ndarray, secs: float, mix: float, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    m = _n(secs)
    ir = rng.standard_normal(m) * np.exp(-_t(m) * (6.9 / secs))
    ir = _filter(ir, lo=200, hi=5000)
    ir /= np.sqrt((ir ** 2).sum()) + 1e-9
    L = len(x) + m
    size = 1 << (L - 1).bit_length()
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:L]
    # wrap the tail onto the start so the loop has no gap
    out = wet[: len(x)].copy()
    out[: m] += wet[len(x):len(x) + m][: len(x)]
    return x * (1 - mix) + out * mix * 2.5


# ------------------------------------------------------------------ drums
_RNG = np.random.default_rng(1234)
_NOISE = _RNG.standard_normal(_n(2.0))


def _noise(n: int, seed: int = 0) -> np.ndarray:
    return np.roll(_NOISE, seed * 997)[:n] if n <= len(_NOISE) else np.random.default_rng(seed).standard_normal(n)


def kick(punch: float = 1.0) -> np.ndarray:
    n = _n(0.45)
    t = _t(n)
    f = 45 + 120 * np.exp(-t * 35)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)
    click = _filter(_noise(n, 3), lo=1500) * np.exp(-t * 200) * 0.4
    return np.tanh((body + click) * 1.6 * punch)


def bass808(f: float, dur: float, glide_to: float | None = None, drive: float = 2.0) -> np.ndarray:
    n = _n(dur)
    t = _t(n)
    fr = f * (1 + 0.8 * np.exp(-t * 60))
    if glide_to:
        g = np.clip((t - dur * 0.55) / (dur * 0.35), 0, 1)
        fr = fr * (glide_to / f) ** g
    x = np.sin(2 * np.pi * np.cumsum(fr) / SR) * _env(n, 0.003, 1.6, 0.05)
    return np.tanh(x * drive) / np.tanh(drive)


def snare(tone: float = 190) -> np.ndarray:
    n = _n(0.3)
    t = _t(n)
    nz = _filter(_noise(n, 5), lo=1200, hi=9000) * np.exp(-t * 16)
    body = np.sin(2 * np.pi * tone * t) * np.exp(-t * 25)
    return nz * 0.8 + body * 0.6


def clap() -> np.ndarray:
    n = _n(0.35)
    t = _t(n)
    nz = _filter(_noise(n, 9), lo=900, hi=6000)
    e = np.exp(-t * 18)
    for d in (0.0, 0.011, 0.023):
        e = e + np.exp(-np.maximum(t - d, 0) * 140) * (t >= d)
    return nz * e * 0.5


def hat(open_: bool = False, seed: int = 0) -> np.ndarray:
    n = _n(0.32 if open_ else 0.06)
    t = _t(n)
    return _filter(_noise(n, 11 + seed), lo=7000) * np.exp(-t * (9 if open_ else 70)) * 0.6


def cowbell(midi: float, dur: float = 0.22) -> np.ndarray:
    """The 808 cowbell (two detuned squares through a band-pass), pitched to a note."""
    n = _n(dur)
    ratio = hz(midi) / 587.0
    x = _osc("square", 587 * ratio, n) + _osc("square", 845 * ratio, n)
    x = _filter(x, lo=500 * ratio, hi=2800 * ratio)
    return x * _env(n, 0.001, 11, 0.02)


def taiko() -> np.ndarray:
    n = _n(0.9)
    t = _t(n)
    f = 70 + 40 * np.exp(-t * 20)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5)
    skin = _filter(_noise(n, 21), hi=900) * np.exp(-t * 30) * 0.6
    return np.tanh((body + skin) * 1.5)


def woodblock(midi: float = 84) -> np.ndarray:
    n = _n(0.12)
    t = _t(n)
    return np.sin(2 * np.pi * hz(midi) * t) * np.exp(-t * 55) + _noise(n, 31) * np.exp(-t * 400) * 0.2


# ------------------------------------------------------------------ instruments
def piano(midi: float, dur: float, vel: float = 1.0) -> np.ndarray:
    n = _n(dur + 1.2)
    t = _t(n)
    f = hz(midi)
    x = np.zeros(n)
    for k in range(1, 9):
        fk = f * k * (1 + 0.0004 * k * k)
        if fk > SR / 2.2:
            break
        x += np.sin(2 * np.pi * fk * t) / k ** 1.4 * np.exp(-t * (1.1 + 0.9 * k))
    hold = np.ones(n)
    off = _n(dur)
    if off < n:
        hold[off:] = np.exp(-_t(n - off) * 9)
    return x * hold * np.minimum(1, t / 0.004) * vel


def pad(midis: list[float], dur: float, bright: float = 1400, attack: float = 0.4) -> np.ndarray:
    n = _n(dur)
    x = np.zeros(n)
    for m in midis:
        for det in (-0.08, 0.0, 0.08):
            x += _osc("saw", hz(m + det), n)
    x = _filter(x / (3 * len(midis)), hi=bright)
    return x * _env(n, attack, 0, min(0.6, dur / 3))


def pluck(midi: float, dur: float = 0.25, bright: float = 1.0) -> np.ndarray:
    n = _n(dur + 0.2)
    t = _t(n)
    f = hz(midi)
    x = np.zeros(n)
    for k in range(1, 7):
        x += _osc("sine", f * k, n) / k ** (1.8 / bright) * np.exp(-t * (8 + 6 * k))
    return x * np.minimum(1, t / 0.002)


def rhodes(midi: float, dur: float) -> np.ndarray:
    n = _n(dur + 0.4)
    t = _t(n)
    f = hz(midi)
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6)
    x *= 1 + 0.25 * np.sin(2 * np.pi * 4.5 * t)
    return x * _env(n, 0.006, 1.4, 0.3)


def brass(midis: list[float], dur: float) -> np.ndarray:
    n = _n(dur)
    x = sum(_osc("saw", hz(m), n) for m in midis) / len(midis)
    t = _t(n)
    bright = 600 + 2400 * np.exp(-t * 6)
    # time-varying brightness: blend a dark and a bright copy
    dark, lit = _filter(x, hi=700), _filter(x, hi=3200)
    mix = (bright - 600) / 2400
    return (dark * (1 - mix) + lit * mix) * _env(n, 0.03, 2.5, 0.08)


def bass_note(midi: float, dur: float, kind: str = "square") -> np.ndarray:
    n = _n(dur)
    return _filter(_osc(kind, hz(midi), n), hi=900) * _env(n, 0.004, 4, 0.03)


# ------------------------------------------------------------------ theory
MINOR = [0, 2, 3, 5, 7, 8, 10]
PHRYGIAN = [0, 1, 3, 5, 7, 8, 10]
MAJOR = [0, 2, 4, 5, 7, 9, 11]


def _deg(scale: list[int], d: int) -> int:
    return scale[d % 7] + 12 * (d // 7)


def _triad(root: int, scale: list[int], d: int, seventh: bool = False) -> list[int]:
    out = [root + _deg(scale, d + i) for i in (0, 2, 4)]
    if seventh:
        out.append(root + _deg(scale, d + 6))
    return out


# ------------------------------------------------------------------ the moods
def _grid(bpm: float):
    beat = 60.0 / bpm
    return beat, beat / 4, beat * 4          # beat, 16th, bar


def _phonk(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [140, 132, 145, 128][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 16
    root = 36 + [1, 5, 3, 0][v % 4]          # C#1, F1, D#1, C1 area
    prog = [[0, 0, 5, 6], [0, 5, 3, 4], [0, 1, 0, 6], [0, 3, 5, 6]][v % 4]
    total = bars * bar
    drums, music, low = (np.zeros(_n(total) + SR) for _ in range(3))
    # pitched cowbell melody: 2-bar phrase from the phrygian scale
    steps = 32
    phrase = []
    for i in range(steps):
        on = rng.random() < (0.7 if i % 4 in (0, 3) else 0.35)
        deg = int(rng.choice([0, 0, 1, 2, 4, 5, 7, 3]))
        phrase.append(deg if on else None)
    kicks = sorted(set([0, 10] + [int(x) for x in rng.choice([3, 6, 7, 11, 14], 2, replace=False)]))
    for b in range(bars):
        t0 = b * bar
        chord = prog[b % 4]
        for i in range(16):
            ti = t0 + i * s16
            if i in kicks:
                _add(drums, kick(1.1), ti, 1.0)
            if i in (8,):                                   # half-time snare/clap on 3
                _add(drums, snare(200), ti, 0.6)
                _add(drums, clap(), ti, 0.55)
            roll = (b % 4 == 3 and i >= 12)
            if i % 2 == 0 or roll or rng.random() < 0.15:
                _add(drums, hat(seed=i), ti, 0.35 if i % 4 == 0 else 0.22)
                if roll:
                    _add(drums, hat(seed=i + 50), ti + s16 / 2, 0.18)
            deg = phrase[(b % 2) * 16 + i]
            if deg is not None and b >= 0:
                note = root + 36 + _deg(PHRYGIAN, deg + chord)
                _add(music, cowbell(note, 0.2), ti, 0.55)
        # 808 on the root of the chord, with a slide into the next bar now and then
        nxt = prog[(b + 1) % 4]
        f = hz(root + _deg(PHRYGIAN, chord))
        glide = hz(root + _deg(PHRYGIAN, nxt)) if b % 2 == 1 else None
        _add(low, bass808(f, bar * 0.95, glide, drive=3.0), t0, 0.9)
        if b % 2 == 0:
            _add(low, bass808(f, bar * 0.3, drive=3.0), t0 + 10 * s16, 0.6)
    music = _reverb(music, 1.4, 0.3, seed=v)
    # sidechain: duck the melody on every kick
    duck = np.ones_like(music)
    for b in range(bars):
        for i in kicks:
            i0 = int((b * bar + i * s16) * SR)
            k = _n(0.18)
            duck[i0:i0 + k] = np.minimum(duck[i0:i0 + k], 0.35 + 0.65 * np.linspace(0, 1, len(duck[i0:i0 + k])))
    mix = drums + low + music * duck
    return np.tanh(mix * 1.3), bpm, bars


def _hype(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [150, 155, 145, 160][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 16
    root = 36 + [2, 4, 0, 5][v % 4]
    prog = [[0, 5, 3, 4], [0, 0, 5, 6], [0, 3, 0, 4], [0, 6, 5, 4]][v % 4]
    total = bars * bar
    drums, music, low = (np.zeros(_n(total) + SR) for _ in range(3))
    lead = [int(x) for x in rng.choice([0, 2, 4, 7, 9], 8)]
    for b in range(bars):
        t0 = b * bar
        chord = prog[b % 4]
        for i in range(16):
            ti = t0 + i * s16
            if i in (0, 7, 10):
                _add(drums, kick(1.0), ti)
            if i in (4, 12):
                _add(drums, clap(), ti, 0.7)
            trip = b % 2 == 1 and i >= 8
            _add(drums, hat(seed=i), ti, 0.25)
            if trip:
                _add(drums, hat(seed=i + 70), ti + s16 / 2, 0.15)
        _add(low, bass808(hz(root + _deg(MINOR, chord)), bar * 0.9, drive=2.5), t0, 0.9)
        for j in range(8):                                   # dark bell lead, 8ths
            note = root + 48 + _deg(MINOR, lead[j] + chord)
            _add(music, pluck(note, 0.18, 1.6), t0 + j * beat / 2, 0.35)
        _add(music, pad([root + 24 + x for x in _deg_list(MINOR, chord)], bar, 1000, 0.05), t0, 0.25)
    music = _reverb(music, 1.6, 0.35, seed=v + 3)
    return np.tanh((drums + low + music) * 1.2), bpm, bars


def _funk(v: int, rng) -> tuple[np.ndarray, float, int]:
    """Brazilian phonk / funk montagem: tamborzao 3-3-2 kick, distorted 808, repeating
    phrygian synth stab, hard sidechain. The 2025-26 edit sound."""
    bpm = [130, 128, 135, 125][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 16
    root = 36 + [4, 1, 6, 3][v % 4]
    total = bars * bar
    drums, music, low = (np.zeros(_n(total) + SR) for _ in range(3))
    kicks = [0, 3, 6, 8, 11, 14]
    riff = [int(x) for x in rng.choice([0, 1, 0, 3, 0, 1, 5, 4], 8)]
    for b in range(bars):
        t0 = b * bar
        for i in range(16):
            ti = t0 + i * s16
            if i in kicks:
                _add(drums, kick(1.2), ti, 0.95)
            if i in (4, 12):
                _add(drums, clap(), ti, 0.6)
            if i in (7, 15) and b % 2:
                _add(drums, snare(260), ti, 0.35)
            if i % 2 == 1:
                _add(drums, hat(seed=i), ti, 0.18)
        for j, deg in enumerate(riff):
            if (j + b) % 3 == 2 and b % 4 == 3:
                continue
            note = root + 36 + _deg(PHRYGIAN, deg)
            stab = _filter(_osc("square", hz(note), _n(s16 * 1.6)) + _osc("saw", hz(note + 12.05), _n(s16 * 1.6)),
                           hi=2400) * _env(_n(s16 * 1.6), 0.002, 9, 0.02)
            _add(music, stab, t0 + j * beat / 2, 0.35)
        _add(low, bass808(hz(root + _deg(PHRYGIAN, riff[0])), bar * 0.48, drive=4.0), t0, 0.9)
        _add(low, bass808(hz(root + _deg(PHRYGIAN, riff[4])), bar * 0.48, drive=4.0), t0 + bar / 2, 0.8)
    music = _reverb(music, 0.8, 0.2, seed=v + 23)
    duck = np.ones_like(music)
    for b in range(bars):
        for i in kicks:
            i0 = int((b * bar + i * s16) * SR)
            k = _n(0.12)
            seg = duck[i0:i0 + k]
            duck[i0:i0 + k] = np.minimum(seg, 0.3 + 0.7 * np.linspace(0, 1, len(seg)))
    return np.tanh((drums + low + music * duck) * 1.5), bpm, bars


def _deg_list(scale, d):
    return [_deg(scale, d), _deg(scale, d + 2), _deg(scale, d + 4)]


def _sad(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [72, 68, 76, 70][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 8
    root = 57 + [0, 2, -3, 5][v % 4]                 # A3-ish
    prog = [[0, 5, 2, 6], [0, 3, 5, 4], [5, 6, 0, 0], [0, 6, 5, 3]][v % 4]
    total = bars * bar
    music = np.zeros(_n(total) + 2 * SR)
    for b in range(bars):
        t0 = b * bar
        ch = _triad(root - 12, MINOR, prog[b % 4])
        _add(music, pad([c - 12 for c in ch], bar, 900, 0.6), t0, 0.35)
        _add(music, piano(ch[0] - 12, bar * 0.95, 0.7), t0)
        arp = [ch[0], ch[1], ch[2], ch[1] + 12 - 12, ch[2], ch[1]]
        for j in range(8):                                 # gentle 8th-note arpeggio
            _add(music, piano(arp[j % len(arp)] + 12 * (j // 6), beat / 2, 0.35), t0 + j * beat / 2)
        if b % 2 == 0:                                       # a sparse melody on top
            for j, dur in enumerate((1.5, 0.5, 2.0)):
                deg = int(rng.choice([0, 2, 4, 6, 7]))
                _add(music, piano(root + 12 + _deg(MINOR, prog[b % 4] + deg), beat * dur, 0.5),
                     t0 + beat * [0, 1.5, 2][j])
    music = _reverb(music[: _n(total)], 2.8, 0.45, seed=v + 7)
    return music, bpm, bars


def _funny(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [118, 124, 112, 128][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 8
    root = 60 + [0, 2, 5, 7][v % 4]
    prog = [[0, 3, 4, 0], [0, 4, 3, 4], [0, 5, 3, 4], [0, 3, 0, 4]][v % 4]
    total = bars * bar
    music, perc = np.zeros(_n(total) + SR), np.zeros(_n(total) + SR)
    melody = [int(x) for x in rng.choice([0, 1, 2, 4, 5, 7, 4, 2], 8)]
    rests = rng.random(8) < 0.25
    for b in range(bars):
        t0 = b * bar
        d = prog[b % 4]
        ch = _triad(root, MAJOR, d)
        for j in range(4):                                   # oom-pah
            if j % 2 == 0:
                _add(music, bass_note(root - 24 + _deg(MAJOR, d + (0 if j == 0 else 4)), beat * 0.5), t0 + j * beat, 0.5)
            else:
                for c in ch:
                    _add(music, pluck(c, 0.15), t0 + j * beat, 0.22)
            _add(perc, woodblock(86 if j % 2 else 81), t0 + j * beat + beat / 2, 0.25)
        for j in range(8):                                   # staccato pizzicato melody
            if rests[j] and b % 2:
                continue
            note = root + 12 + _deg(MAJOR, melody[j] + (d if b % 2 else 0))
            _add(music, pluck(note, 0.12, 1.4), t0 + j * beat / 2, 0.45)
        if b % 4 == 3:
            for k, m in enumerate((7, 9, 11, 12)):            # silly run up into the next phrase
                _add(music, pluck(root + 12 + m, 0.08, 1.4), t0 + bar - beat + k * s16, 0.35)
    music = _reverb(music, 0.9, 0.18, seed=v + 11)
    return music + perc, bpm, bars


def _epic(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [95, 100, 90, 105][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 8
    root = 50 + [0, 2, -2, 3][v % 4]
    prog = [[0, 5, 2, 6], [0, 3, 5, 6], [0, 6, 5, 6], [0, 5, 6, 4]][v % 4]
    total = bars * bar
    music, perc = np.zeros(_n(total) + SR), np.zeros(_n(total) + SR)
    pattern = [0, 3, 4, 6, 8, 11, 12, 14]
    for b in range(bars):
        t0 = b * bar
        ch = _triad(root, MINOR, prog[b % 4])
        _add(music, pad([c - 12 for c in ch] + [ch[0] + 12], bar, 2200, 0.2), t0, 0.45)
        _add(music, brass([c for c in ch], beat * 1.2), t0, 0.5)
        if b % 2:
            _add(music, brass([c + 12 for c in ch], beat * 0.6), t0 + 2.5 * beat, 0.35)
        for i in pattern:
            _add(perc, taiko(), t0 + i * s16, 0.8 if i in (0, 8) else 0.45)
        _add(perc, snare(160), t0 + 2 * beat, 0.25)
        _add(music, bass_note(ch[0] - 24, bar * 0.9, "saw"), t0, 0.4)
    music = _reverb(music, 2.2, 0.35, seed=v + 13)
    return np.tanh((music + perc) * 1.1), bpm, bars


def _chill(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [80, 76, 84, 72][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 8
    root = 55 + [0, 3, -2, 5][v % 4]
    prog = [[1, 4, 0, 5], [0, 5, 1, 4], [3, 2, 1, 0], [5, 1, 4, 0]][v % 4]
    total = bars * bar
    music, drums = np.zeros(_n(total) + SR), np.zeros(_n(total) + SR)
    swing = s16 * 0.18
    for b in range(bars):
        t0 = b * bar
        ch = _triad(root, MAJOR, prog[b % 4], seventh=True)
        for c in ch:
            _add(music, rhodes(c, bar * 0.9), t0 + 0.012 * ch.index(c), 0.25)
        _add(music, bass_note(ch[0] - 24, beat * 1.5, "sine"), t0, 0.6)
        _add(music, bass_note(ch[0] - 24 + 7, beat, "sine"), t0 + 2.5 * beat, 0.45)
        for i in range(16):
            ti = t0 + i * s16 + (swing if i % 2 else 0)
            if i in (0, 7, 10):
                _add(drums, kick(0.7), ti, 0.55)
            if i in (4, 12):
                _add(drums, snare(220) * 0.7, ti, 0.4)
            if i % 2 == 0:
                _add(drums, hat(seed=i), ti, 0.15)
    music = _reverb(music, 1.6, 0.3, seed=v + 17)
    mix = _filter(music + drums, hi=5200)
    crackle = np.zeros_like(mix)
    pos = rng.integers(0, len(mix), int(total * 8))
    crackle[pos] = rng.standard_normal(len(pos)) * 0.06
    return mix + _filter(crackle, lo=1500) + _filter(rng.standard_normal(len(mix)) * 0.004, hi=3000), bpm, bars


def _suspense(v: int, rng) -> tuple[np.ndarray, float, int]:
    bpm = [60, 66, 56, 72][v % 4]
    beat, s16, bar = _grid(bpm)
    bars = 8
    root = 38 + [0, 1, 3, -1][v % 4]
    total = bars * bar
    n = _n(total)
    t = _t(n)
    drone = (_osc("saw", hz(root), n) + _osc("saw", hz(root + 0.1), n) + 0.5 * _osc("saw", hz(root + 1), n))
    drone = _filter(drone, hi=500) * (0.6 + 0.4 * np.sin(2 * np.pi * t / (bar * 2)) ** 2)
    high = _filter(_osc("sine", hz(root + 49), n) + _osc("sine", hz(root + 50), n), hi=4000) * 0.12
    high *= np.linspace(0.3, 1.0, n)                          # tension rises
    perc = np.zeros(n + SR)
    for b in range(bars):
        for j in range(4):
            tb = b * bar + j * beat
            _add(perc, kick(0.6), tb, 0.5)                   # heartbeat: lub-dub
            _add(perc, kick(0.4), tb + 0.18, 0.3)
            _add(perc, woodblock(96), tb + beat / 2, 0.12)   # clock tick
    mix = drone * 0.5 + high + perc[:n]
    return _reverb(mix, 2.5, 0.35, seed=v + 19), bpm, bars


BUILDERS = {"phonk": _phonk, "hype": _hype, "sad": _sad, "funny": _funny,
            "epic": _epic, "chill": _chill, "suspense": _suspense, "funk": _funk}


# ------------------------------------------------------------------ public
def cache_dir() -> pathlib.Path:
    return config.DATA_DIR / "music_gen"


def render(mood: str, variant: int = 0) -> np.ndarray:
    """The raw mono track (float, peak 0.9), its BPM and bar count - no file written."""
    if mood not in BUILDERS:
        raise ValueError(f"unknown mood {mood!r}")
    rng = np.random.default_rng(1000 * (MOODS.index(mood) + 1) + variant)
    x, bpm, bars = BUILDERS[mood](variant % VARIANTS, rng)
    x = np.asarray(x[: _n(bars * 4 * 60.0 / bpm)], float)
    x = _filter(x, lo=30)
    x = x / (np.abs(x).max() + 1e-9) * 0.9
    return x, float(bpm), bars


def track(mood: str, variant: int = 0) -> Generated:
    """Cached generated track for a mood (written once, about 1 MB as AAC)."""
    variant %= VARIANTS
    d = cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"clipszone_{mood}_{variant + 1}_v{VERSION}.m4a"
    meta = out.with_suffix(".bpm")
    if out.exists() and meta.exists():
        bpm, bars = meta.read_text().split()
        return Generated(out, mood, variant, float(bpm), int(bars))
    x, bpm, bars = render(mood, variant)
    # slight stereo width: the right channel is delayed by 9 ms
    d9 = int(0.009 * SR)
    left, right = x, np.concatenate([x[-d9:], x[:-d9]])
    data = (np.stack([left, right], axis=1) * 32767).astype(np.int16)
    wav = out.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(data.tobytes())
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "128k",
                        str(out)], check=True)
        wav.unlink()
    except Exception:  # noqa: BLE001 - no AAC encoder: keep the wav
        out = wav
    meta = out.with_suffix(".bpm")
    meta.write_text(f"{bpm} {bars}")
    return Generated(out, mood, variant, bpm, bars)
