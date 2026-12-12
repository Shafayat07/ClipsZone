"""Detect background music in a clip from its audio alone (no API, numpy only).

YouTube hides the song credit on most Shorts, so we listen instead:

  * beat strength  - how regular the onsets are at a musical tempo (60-200 BPM).
                     Speech has onsets too, but they are irregular; a drum beat repeats.
  * bpm            - the tempo of that beat
  * bass ratio     - share of energy below 150 Hz (phonk / trap edits are very bass-heavy)
  * sustain        - share of frames that are not near-silent (music beds fill the gaps
                     between sentences, plain speech does not)

These are heuristics tuned on synthetic audio; treat them as estimates.
"""
from __future__ import annotations

import pathlib
import subprocess

import numpy as np

SR = 11025
N_FFT = 1024
HOP = 256
FPS = SR / HOP
MAX_SECONDS = 90
TONAL_MIN = 0.75


def load(path: str | pathlib.Path, seconds: float = MAX_SECONDS) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-t", str(seconds),
                          "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def _spectrogram(y: np.ndarray) -> np.ndarray:
    n = 1 + (len(y) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    return np.abs(np.fft.rfft(y[idx] * np.hanning(N_FFT), axis=1))


def _onset(mag: np.ndarray) -> np.ndarray:
    flux = np.maximum(np.diff(np.log1p(100 * mag), axis=0), 0).sum(axis=1)
    k = max(1, int(FPS * 0.4))
    local = np.convolve(flux, np.ones(k) / k, mode="same")
    return np.maximum(flux - local, 0)


def _periodicity(env: np.ndarray) -> tuple[float, float]:
    """Return (strength 0..1, bpm) of the most regular beat in an onset envelope."""
    env = env - env.mean()
    if len(env) < FPS * 4 or not np.any(env):
        return 0.0, 0.0
    n = len(env)
    f = np.fft.rfft(env, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    ac = ac / (ac[0] + 1e-12)
    lags = np.arange(int(FPS * 60 / 200), int(FPS * 60 / 60) + 1)
    lags = lags[lags * 2 < n]
    if lags.size == 0:
        return 0.0, 0.0
    # A real beat repeats: score each lag by its first two multiples, prefer ~120 BPM.
    score = (ac[lags] + ac[np.minimum(lags * 2, n - 1)]) / 2
    bpm = 60 * FPS / lags
    prior = np.exp(-0.5 * (np.log2(bpm / 120) / 0.9) ** 2)
    best = int(np.argmax(score * prior))
    # Half-tempo trap: if the beat at double speed is nearly as regular, report that.
    half = int(np.argmin(np.abs(lags - lags[best] / 2)))
    if abs(lags[half] * 2 - lags[best]) <= 1 and score[half] >= 0.6 * score[best] and bpm[half] <= 180:
        best = half
    return float(max(score[best], 0)), float(bpm[best])


def _tonal(mag: np.ndarray, freqs: np.ndarray) -> float:
    """How steady the pitched content is: sustained notes/chords keep the same spectral
    peaks for seconds, a speaking voice slides around. 0..1."""
    band = (freqs > 80) & (freqs < 2500)
    m = mag[:, band]
    if m.shape[0] < FPS * 2:
        return 0.0
    loud = m.max(axis=1, keepdims=True)
    pk = np.zeros_like(m, dtype=bool)
    pk[:, 1:-1] = ((m[:, 1:-1] > m[:, :-2]) & (m[:, 1:-1] > m[:, 2:]) & (m[:, 1:-1] > 0.1 * loud)
                    & (m[:, 1:-1] > 8 * np.median(m, axis=1, keepdims=True)))
    pk = pk | np.roll(pk, 1, axis=1) | np.roll(pk, -1, axis=1)     # allow 1-bin wobble
    win = int(FPS * 1.5)
    vals = []
    for i in range(0, pk.shape[0] - win + 1, win):
        frac = pk[i:i + win].mean(axis=0)
        vals.append(np.sort(frac)[-3:].mean())
    return float(np.median(vals)) if vals else 0.0


def analyse(y: np.ndarray) -> dict:
    if len(y) < SR * 3:
        return {"music": None}
    mag = _spectrogram(y)
    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
    power = mag ** 2
    frame_e = power.sum(axis=1)
    low = freqs < 150
    bass_ratio = float(power[:, low].sum() / (power.sum() + 1e-12))
    sustain = float(np.mean(frame_e > np.percentile(frame_e, 90) * 0.02))
    # Beats live in the kick (low) and hi-hat (high) bands, where speech is weaker.
    bands = {"full": np.ones_like(low), "low": freqs < 200, "high": freqs > 4000}
    best = (0.0, 0.0)
    for sel in bands.values():
        s, b = _periodicity(_onset(mag[:, sel]))
        if s > best[0]:
            best = (s, b)
    strength, bpm = best
    tonal = _tonal(mag, freqs)
    beat = strength >= 0.16
    music = beat or (tonal >= TONAL_MIN and sustain >= 0.9)
    return {"music": bool(music), "beat": bool(beat), "beat_strength": round(strength, 3),
            "bpm": round(bpm) if beat else None, "tonal": round(tonal, 3),
            "bass_ratio": round(bass_ratio, 3), "bass_heavy": bool(beat and bass_ratio >= 0.35),
            "sustain": round(sustain, 3)}


def analyse_file(path: str | pathlib.Path) -> dict:
    return analyse(load(path))


def beat_times(path: str | pathlib.Path, seconds: float = 40.0) -> tuple[float, list[float]]:
    """(bpm, beat times in seconds) of a music track, for cutting an edit on the beat.
    Tempo from the onset autocorrelation, phase = the offset whose beat grid lands on the
    strongest onsets. Falls back to (0, []) when no steady beat is found."""
    y = load(path, seconds)
    if len(y) < SR * 4:
        return 0.0, []
    env = _onset(_spectrogram(y))
    strength, bpm = _periodicity(env)
    if bpm <= 0 or strength < 0.05:
        return 0.0, []
    period = 60 * FPS / bpm
    phases = np.arange(0, period, 0.5)
    score = [env[np.minimum(np.round(np.arange(p, len(env), period)).astype(int), len(env) - 1)].sum()
             for p in phases]
    p0 = phases[int(np.argmax(score))]
    lag = N_FFT / SR - HOP / SR / 4        # an onset shows up ~one window before the hit
    beats = [float(t / FPS + lag) for t in np.arange(p0, len(env), period)]
    if bpm < 95:                           # half-time feel: cut on the real beat in between
        beats = sorted(beats + [b + 30 / bpm for b in beats])
        bpm *= 2
    return round(bpm, 1), [b for b in beats if b < len(y) / SR]
