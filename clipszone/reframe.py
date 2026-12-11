"""Auto-reframe 16:9 -> 9:16.

Detects faces in the clip to decide the layout the way clippers do it:
  * small face sitting in a corner for the whole clip -> streamer facecam -> SPLIT
    (facecam on top, gameplay underneath)
  * big face(s) -> talking head / podcast / movie close-up -> CROP that follows the
    speaker, re-centred on every shot change
  * no faces -> BLUR_FIT (whole frame letterboxed over a blurred copy)
"""
from __future__ import annotations

import json
import pathlib
import subprocess
from dataclasses import dataclass, field

import numpy as np

SAMPLE_W = 480


@dataclass
class Plan:
    layout: str                                # crop | split | blur_fit
    src_w: int
    src_h: int
    crop_segments: list = field(default_factory=list)   # [(t0, t1, x_left)] clip-relative
    cam_rect: tuple | None = None              # (x, y, w, h) source px for split top
    game_rect: tuple | None = None             # (x, y, w, h) source px for split bottom


def probe(path: pathlib.Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    return {"w": int(st["width"]), "h": int(st["height"]),
            "duration": float(d["format"].get("duration", 0))}


def _frames(path: pathlib.Path, start: float, dur: float, sw: int, sh: int, fps: float = 2):
    h = int(round(SAMPLE_W * sh / sw / 2) * 2)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
           "-i", str(path), "-vf", f"fps={fps},scale={SAMPLE_W}:{h}", "-f", "rawvideo",
           "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (SAMPLE_W * h)
    return np.frombuffer(raw[: n * SAMPLE_W * h], np.uint8).reshape(n, h, SAMPLE_W), fps


def _detector():
    import cv2
    return cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")


def detect_faces(path: pathlib.Path, start: float, dur: float, sw: int, sh: int):
    """[(t, cx, cy, w, h)] in source pixels, t relative to clip start."""
    import cv2
    frames, fps = _frames(path, start, dur, sw, sh)
    det = _detector()
    scale = sw / SAMPLE_W
    out = []
    for i, f in enumerate(frames):
        f = cv2.equalizeHist(f)
        faces = det.detectMultiScale(f, scaleFactor=1.12, minNeighbors=6, minSize=(18, 18))
        if len(faces) == 0:
            continue
        x, y, w, h = max(faces, key=lambda r: r[2] * r[3])   # biggest face
        out.append((i / fps, (x + w / 2) * scale, (y + h / 2) * scale, w * scale, h * scale))
    return out, len(frames)


def plan(path: pathlib.Path, start: float, dur: float, layout: str,
         scenes: list[float] | None = None, out_w: int = 1080, out_h: int = 1920,
         top_h: int = 760) -> Plan:
    info = probe(path)
    sw, sh = info["w"], info["h"]
    if sw / sh <= out_w / out_h + 0.02:            # already vertical
        return Plan("crop", sw, sh, [(0, dur, 0)])
    if layout == "blur_fit":
        return Plan("blur_fit", sw, sh)
    try:
        faces, nframes = detect_faces(path, start, dur, sw, sh)
    except Exception:
        faces, nframes = [], 0
    hit_rate = len(faces) / max(nframes, 1)
    crop_w = int(sh * out_w / out_h) // 2 * 2

    if layout in ("auto", "split") and faces and hit_rate > 0.3:
        cx = np.median([f[1] for f in faces]); cy = np.median([f[2] for f in faces])
        fw = np.median([f[3] for f in faces])
        spread = np.std([f[1] for f in faces]) / sw
        small = fw < sw * 0.13
        cornerish = (cx < sw * 0.33 or cx > sw * 0.67) or (cy > sh * 0.6 or cy < sh * 0.3)
        if (small and cornerish and spread < 0.05) or layout == "split":
            # Facecam rectangle: face box grown ~3.2x, matched to the top panel aspect.
            aspect = out_w / top_h
            ch = min(sh, fw * 3.2 / aspect * 1.25)
            cw = min(sw, ch * aspect)
            ch = cw / aspect
            x = float(np.clip(cx - cw / 2, 0, sw - cw)); y = float(np.clip(cy - ch / 2, 0, sh - ch))
            # Gameplay: centre region of the frame matched to the bottom panel aspect.
            g_aspect = out_w / (out_h - top_h)
            gh = sh; gw = gh * g_aspect
            if gw > sw:
                gw = sw; gh = gw / g_aspect
            gx = (sw - gw) / 2; gy = (sh - gh) / 2
            ev = lambda v: int(v) // 2 * 2
            return Plan("split", sw, sh, cam_rect=(ev(x), ev(y), ev(cw), ev(ch)),
                        game_rect=(ev(gx), ev(gy), ev(gw), ev(gh)))

    if layout in ("auto", "crop") and faces and hit_rate > 0.15:
        bounds = [0.0] + [s - start for s in (scenes or []) if 0 < s - start < dur] + [dur]
        segs, last_x = [], None
        for a, b in zip(bounds, bounds[1:]):
            xs = [f[1] for f in faces if a <= f[0] < b]
            if xs:
                cx = float(np.median(xs))
            elif last_x is not None:
                cx = last_x
            else:
                cx = float(np.median([f[1] for f in faces]))
            last_x = cx
            x = int(np.clip(cx - crop_w / 2, 0, sw - crop_w)) // 2 * 2
            if segs and abs(segs[-1][2] - x) < sw * 0.04:   # avoid tiny jitter moves
                segs[-1] = (segs[-1][0], b, segs[-1][2])
            else:
                segs.append((a, b, x))
        return Plan("crop", sw, sh, segs)

    if layout == "crop":
        return Plan("crop", sw, sh, [(0, dur, (sw - crop_w) // 2 // 2 * 2)])
    return Plan("blur_fit", sw, sh)
