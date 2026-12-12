"""Beat-synced movie/series edits (the "skslayed" preset).

Instead of one continuous cut of a scene, the clip is rebuilt on the music's beat grid:

    [cold open: the punchline shot, 2 beats]        (when hook_first is on)
    [build-up: shots from the scene, 2 beats each, the last ones 1 beat - speeding up]
    [punchline: slow motion 0.5x for 2 beats, then a 1-beat freeze]
    [sigma tail: 5-7 one-beat slow-mo close-ups of the main character]

Output length is a whole number of beats inside the style's min/max length and hard cap.
The original dialogue is dropped (style.mute_source) and one music track carries the edit.

The main character is the biggest face at the punchline. Tail close-ups are matched to it
with OpenCV's SFace face recogniser when its model is available (downloaded once, ~10 MB,
Apache-2.0); otherwise the tail uses single-face close-ups found around the scene.
"""
from __future__ import annotations

import logging
import pathlib
import urllib.request
from dataclasses import dataclass, field

import numpy as np

from . import config
from .reframe import _frames, _use_yunet, probe

log = logging.getLogger(__name__)

SFACE_NAME = "face_recognition_sface_2021dec_int8.onnx"
SFACE_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
             "face_recognition_sface/" + SFACE_NAME)


@dataclass
class Edit:
    keep: list[tuple[float, float, float]]      # (src a, src b, speed) relative to `lo`; speed 0 = freeze
    lo: float                                   # absolute source time the ranges are relative to
    hi: float
    length: float                               # output seconds
    bpm: float
    punch_at: float                             # output time of the punchline (slow-mo start)
    tail_at: float | None                       # output time the sigma tail starts
    cuts: list[float] = field(default_factory=list)    # output times of every cut
    pulses: list[float] = field(default_factory=list)  # output beat times inside the build-up
    tail_matched: bool = False                  # tail shots matched to the main character


def beat_grid(bpm: float, beats: list[float], need: float) -> tuple[list[float], float]:
    """Output-time beat grid starting at 0. Uses the track's own spacing when known."""
    if bpm <= 0 or len(beats) < 4:
        bpm = 140.0
    step = 60.0 / bpm
    return [i * step for i in range(int(need / step) + 2)], step


# ---------------------------------------------------------------- main character
def _sface():
    import cv2
    for d in (config.ASSETS_DIR / "models", config.DATA_DIR / "models"):
        if (d / SFACE_NAME).exists():
            return cv2.FaceRecognizerSF.create(str(d / SFACE_NAME), "")
    if config.FACE_MATCH_DOWNLOAD:
        dest = config.DATA_DIR / "models" / SFACE_NAME
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".part")
            urllib.request.urlretrieve(SFACE_URL, tmp)          # noqa: S310 (fixed https URL)
            tmp.replace(dest)
            return cv2.FaceRecognizerSF.create(str(dest), "")
        except Exception as e:  # noqa: BLE001
            log.warning("Face matcher unavailable (%s): sigma tail uses close-ups only", e)
    return None


def closeups(src: pathlib.Path, lo: float, hi: float, ref_t: float, n: int = 7,
             fps: float = 2.0) -> tuple[list[float], bool]:
    """Source times (relative to lo) of single-face close-ups of the main character
    (the biggest face near `ref_t`, absolute). Returns (times, matched_by_identity)."""
    import cv2
    if not _use_yunet() or hi - lo < 2:
        return [], False
    info = probe(src)
    frames, f_fps = _frames(src, lo, hi - lo, info["w"], info["h"], fps=fps, color=True)
    if not len(frames):
        return [], False
    h, w = frames.shape[1:3]
    det = cv2.FaceDetectorYN.create(str(config.YUNET_MODEL), "", (w, h), 0.6, 0.3, 50)
    rows = []
    for i, img in enumerate(frames):
        _, faces = det.detect(img)
        if faces is None or not len(faces):
            continue
        faces = faces[np.argsort(-faces[:, 2] * faces[:, 3])]
        big = faces[0]
        second = faces[1][2] * faces[1][3] if len(faces) > 1 else 0
        if big[3] < 0.15 * h or second > 0.35 * big[2] * big[3]:
            continue                                   # not a close-up of one person
        rows.append((i / f_fps, img, big))
    if not rows:
        return [], False
    rel_ref = ref_t - lo
    ref = min(rows, key=lambda r: abs(r[0] - rel_ref))
    rec = _sface() if abs(ref[0] - rel_ref) < 4 else None
    scored = []
    if rec is not None:
        ref_feat = rec.feature(rec.alignCrop(ref[1], ref[2]))
        for t, img, face in rows:
            sim = rec.match(ref_feat, rec.feature(rec.alignCrop(img, face)), cv2.FaceRecognizerSF_FR_COSINE)
            if sim >= 0.3:
                scored.append((float(sim) + face[3] / h, t))
    else:
        scored = [(float(face[3] / h), t) for t, _, face in rows]
    scored.sort(reverse=True)
    picked: list[float] = []
    for _, t in scored:
        if all(abs(t - p) >= 1.5 for p in picked) and abs(t - rel_ref) >= 0.75:
            picked.append(t)
        if len(picked) >= n:
            break
    return sorted(picked), rec is not None


# ------------------------------------------------------------------- the plan
def plan(start: float, end: float, peak: float, bpm: float, beats: list[float],
         scenes: list[float], tail_times: list[float], *, min_len: float, max_len: float,
         hook_first: bool, media_lo: float = 0.0, media_hi: float | None = None,
         tail_matched: bool = False) -> Edit:
    """Build the beat edit. Times are absolute source seconds; `tail_times` are relative to
    `start - margin` as returned by closeups(lo=...) - pass them already absolute."""
    target = min(max(16.0, min_len), max_len)
    grid, b = beat_grid(bpm, beats, target)
    n_total = max(int(min_len / b) + 1, min(int(target / b), int(max_len / b)))
    tail_n = min(7, len(tail_times)) if len(tail_times) >= 5 else 0
    open_n = 2 if hook_first else 0
    punch_n = 3                                       # 2 beats slow-mo + 1 beat freeze
    body_n = n_total - open_n - punch_n - tail_n
    if body_n < 6 and tail_n:                         # short clip: drop tail shots first
        tail_n = max(0, min(tail_n, n_total - open_n - punch_n - 6))
        tail_n = tail_n if tail_n >= 5 else 0
        body_n = n_total - open_n - punch_n - tail_n

    segs: list[tuple[float, float, float]] = []      # absolute (a, b, speed)
    if open_n:
        a = max(media_lo, peak - 0.25 * b)
        segs.append((a, a + open_n * b, 1.0))
    # build-up: 2-beat shots, the last two 1-beat (accelerating into the punchline)
    lens = [2] * max(0, (body_n - 2) // 2) + [1] * (body_n - 2 * max(0, (body_n - 2) // 2))
    body_out = sum(lens) * b
    end_src = peak - 0.5 * b
    window = min(max(body_out, end_src - max(start, media_lo)), body_out * 2.5)
    s0 = max(media_lo, end_src - window)
    slot = (end_src - s0) / max(len(lens), 1)
    body = []
    for i, k in enumerate(lens):
        a = s0 + i * slot
        dur = k * b
        near = [c for c in scenes if a - 0.4 <= c <= a + slot / 2 and c + dur <= end_src]
        if near:
            a = near[0] + 0.05                       # start the shot on a real camera cut
        a = min(a, end_src - dur)
        body.append((max(media_lo, a), max(media_lo, a) + dur, 1.0))
    segs += body
    punch_src = (peak - 0.5 * b, peak + 0.5 * b)
    segs.append((punch_src[0], punch_src[1], 0.5))
    segs.append((punch_src[1], punch_src[1] + b, 0.0))   # freeze on the last punch frame
    for t in [t for t in tail_times if media_hi is None or t + 0.6 * b <= media_hi][:tail_n]:
        segs.append((t, t + 0.6 * b, 0.6))

    lo = min(a for a, _, _ in segs)
    hi = max(bb for _, bb, _ in segs) + 0.1
    if media_hi is not None:
        hi = min(hi, media_hi)
    keep = [(a - lo, bb - lo, sp) for a, bb, sp in segs]
    outs = [((bb - a) / sp) if sp else (bb - a) for a, bb, sp in segs]
    cuts, t = [], 0.0
    for o in outs:
        cuts.append(round(t, 3))
        t += o
    length = t
    n_open = 1 if open_n else 0                        # the cold open is one shot
    punch_at = cuts[n_open + len(body)]
    n_tail = len(segs) - n_open - len(body) - 2
    tail_at = cuts[n_open + len(body) + 2] if n_tail else None
    body_start = cuts[n_open]
    pulses = [g for g in grid if body_start <= g < punch_at]
    return Edit(keep=keep, lo=lo, hi=hi, length=round(length, 3), bpm=round(60 / b, 1),
                punch_at=punch_at, tail_at=tail_at, cuts=cuts[1:], pulses=pulses,
                tail_matched=tail_matched)
