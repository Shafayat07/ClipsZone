"""Auto-reframe 16:9 -> 9:16, choosing the layout the way clippers do:

  * small face sitting in a corner the whole clip -> streamer facecam -> SPLIT
    (facecam on top, gameplay underneath)
  * two people side by side (podcast / interview wide shot) -> DUO
    (left person on top, right person underneath)
  * one big face -> talking head / vlog / movie close-up -> CROP that follows the
    speaker, re-centred on every shot change
  * no faces -> crop that follows the motion (sports, gameplay) or BLUR_FIT
    (whole frame letterboxed over a blurred copy)

Faces are found with OpenCV's YuNet DNN detector (catches faces turned sideways or down,
small faces and faces under overlays, which the old Haar cascade missed). A channel profile
can also pin the facecam rectangle by hand (`facecam_rect`), which always wins.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
from dataclasses import dataclass, field

import logging

import numpy as np

from . import config

log = logging.getLogger(__name__)

SAMPLE_W = 480
TOP_H = 760          # facecam panel height in the split layout


@dataclass
class Plan:
    layout: str                                # crop | split | duo | blur_fit
    src_w: int
    src_h: int
    crop_segments: list = field(default_factory=list)   # [(t0, t1, x_left)] clip-relative
    cam_rect: tuple | None = None              # split: facecam (x, y, w, h); duo: top person
    game_rect: tuple | None = None             # split: gameplay;              duo: bottom person
    zoom: float = 1.0                          # blur_fit: foreground zoom (crops the sides)
    note: str = ""                             # why this layout (for warnings / the UI)


def probe(path: pathlib.Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    return {"w": int(st["width"]), "h": int(st["height"]),
            "duration": float(d["format"].get("duration", 0))}


def video_span(path: pathlib.Path) -> tuple[float, float]:
    """(first, last) timestamp of the actual VIDEO stream. Merged downloads can have a video
    track that stops before the audio; rendering past it gives black frames."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "packet=pts_time", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    ts = [float(x) for x in out.split() if x.strip() and x.strip() != "N/A"]
    if not ts:
        d = probe(path)["duration"]
        return 0.0, d
    return min(ts), max(ts)


def _frames(path: pathlib.Path, start: float, dur: float, sw: int, sh: int, fps: float = 2,
            color: bool = False):
    h = int(round(SAMPLE_W * sh / sw / 2) * 2)
    ch = 3 if color else 1
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
           "-i", str(path), "-vf", f"fps={fps},scale={SAMPLE_W}:{h}", "-f", "rawvideo",
           "-pix_fmt", "bgr24" if color else "gray", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (SAMPLE_W * h * ch)
    shape = (n, h, SAMPLE_W, 3) if color else (n, h, SAMPLE_W)
    return np.frombuffer(raw[: n * SAMPLE_W * h * ch], np.uint8).reshape(shape), fps


_yunet = None


def _use_yunet() -> bool:
    import cv2
    return (config.FACE_DETECTOR == "yunet" and config.YUNET_MODEL.exists()
            and hasattr(cv2, "FaceDetectorYN"))


def _detector():
    import cv2
    return cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")


def _yunet_faces(img: np.ndarray) -> list[tuple[float, float, float, float]]:
    global _yunet
    import cv2
    if _yunet is None:
        _yunet = cv2.FaceDetectorYN.create(str(config.YUNET_MODEL), "", (320, 320), 0.6, 0.3, 50)
    h, w = img.shape[:2]
    _yunet.setInputSize((w, h))
    _, faces = _yunet.detect(img)
    if faces is None:
        return []
    return [(float(x + fw / 2), float(y + fh / 2), float(fw), float(fh)) for x, y, fw, fh in faces[:, :4]]


def detect_faces(path: pathlib.Path, start: float, dur: float, sw: int, sh: int):
    """Per sampled frame: (t, [(cx, cy, w, h), ...] biggest first) in source pixels."""
    import cv2
    yunet = _use_yunet()
    frames, fps = _frames(path, start, dur, sw, sh, color=yunet)
    scale = sw / SAMPLE_W
    out = []
    if yunet:
        for i, f in enumerate(frames):
            boxes = [(x * scale, y * scale, w * scale, h * scale) for x, y, w, h in _yunet_faces(f)]
            boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
            out.append((i / fps, boxes))
        gray = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames]) if len(frames) else frames
        return out, gray
    det = _detector()
    for i, f in enumerate(frames):
        f = cv2.equalizeHist(f)
        faces = det.detectMultiScale(f, scaleFactor=1.12, minNeighbors=6, minSize=(18, 18))
        boxes = sorted(((x + w / 2) * scale, (y + h / 2) * scale, w * scale, h * scale)
                       for x, y, w, h in faces)
        boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
        out.append((i / fps, boxes))
    return out, frames


def motion_centres(frames: np.ndarray, fps: float, sw: int) -> list[tuple[float, float]]:
    """Horizontal centre of movement per frame (for sports / gameplay without faces)."""
    out = []
    for i in range(1, len(frames)):
        d = np.abs(frames[i].astype(np.int16) - frames[i - 1].astype(np.int16)).sum(axis=0)
        if d.sum() < 1e-3:
            continue
        x = np.arange(d.size)
        out.append((i / fps, float((d * x).sum() / d.sum()) * sw / frames.shape[2]))
    return out


def classify(faces: list) -> dict:
    """What the face detections say about the shot."""
    n = max(len(faces), 1)
    with_face = [b for _, b in faces if b]
    hit = len(with_face) / n
    if not with_face:
        return {"kind": "none", "hit": 0.0}
    duo = [b for b in with_face if len(b) >= 2 and 0.6 < (b[1][2] / b[0][2]) < 1.6]
    if len(duo) / n > 0.4:
        return {"kind": "duo", "hit": hit, "pairs": duo}
    return {"kind": "single", "hit": hit, "faces": [b[0] for b in with_face]}


def face_hint(path: pathlib.Path, start: float, dur: float) -> str:
    """facecam | duo | face | none - used to pick an edit style automatically."""
    info = probe(path)
    sw, sh = info["w"], info["h"]
    try:
        faces, _ = detect_faces(path, start, dur, sw, sh)
    except Exception:  # noqa: BLE001
        return "none"
    c = classify(faces)
    if c["kind"] == "duo":
        return "duo"
    if c["kind"] == "single" and c["hit"] > 0.3:
        fw = np.median([f[2] for f in c["faces"]])
        cx = np.median([f[0] for f in c["faces"]])
        if fw < sw * 0.13 and (cx < sw * 0.33 or cx > sw * 0.67):
            return "facecam"
        return "face"
    return "none"


def _ev(v) -> int:
    return int(v) // 2 * 2


def _rect_around(cx, cy, fw, aspect, sw, sh, grow=3.2):
    ch = min(sh, fw * grow / aspect * 1.25)
    cw = min(sw, ch * aspect)
    ch = cw / aspect
    x = float(np.clip(cx - cw / 2, 0, sw - cw))
    y = float(np.clip(cy - ch * 0.45, 0, sh - ch))
    return (_ev(x), _ev(y), _ev(cw), _ev(ch))


def _per_shot(points: list[tuple[float, float]], bounds: list[float], crop_w: int, sw: int):
    segs, last = [], None
    for a, b in zip(bounds, bounds[1:]):
        xs = [x for t, x in points if a <= t < b]
        cx = float(np.median(xs)) if xs else (last if last is not None else
                                              float(np.median([x for _, x in points])))
        last = cx
        x = _ev(np.clip(cx - crop_w / 2, 0, sw - crop_w))
        if segs and abs(segs[-1][2] - x) < sw * 0.04:      # ignore tiny moves (no jitter)
            segs[-1] = (segs[-1][0], b, segs[-1][2])
        else:
            segs.append((a, b, x))
    return segs


def _split_plan(cam: tuple, sw: int, sh: int, out_w: int, out_h: int, note: str) -> Plan:
    g_aspect = out_w / (out_h - TOP_H)
    gh = sh; gw = gh * g_aspect
    if gw > sw:
        gw = sw; gh = gw / g_aspect
    return Plan("split", sw, sh, cam_rect=cam,
                game_rect=(_ev((sw - gw) / 2), _ev((sh - gh) / 2), _ev(gw), _ev(gh)), note=note)


def fit_rect(rect: tuple, aspect: float, sw: int, sh: int) -> tuple:
    """Grow a rectangle (x, y, w, h) to `aspect` around its centre, inside the frame."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    if w > sw:
        w, h = sw, sw / aspect
    if h > sh:
        h, w = sh, sh * aspect
    x = float(np.clip(cx - w / 2, 0, sw - w))
    y = float(np.clip(cy - h / 2, 0, sh - h))
    return (_ev(x), _ev(y), _ev(w), _ev(h))


def plan(path: pathlib.Path, start: float, dur: float, layout: str,
         scenes: list[float] | None = None, out_w: int = 1080, out_h: int = 1920,
         facecam_rect: tuple | None = None, facecam_required: bool = False) -> Plan:
    """`facecam_rect` = (x, y, w, h) as fractions of the source frame, set once per streamer
    in the channel profile. With `facecam_required`, a clip that can't keep the facecam on
    screen is flagged in Plan.note instead of silently cropping it away."""
    info = probe(path)
    sw, sh = info["w"], info["h"]
    if sw / sh <= out_w / out_h + 0.02:            # already vertical
        return Plan("crop", sw, sh, [(0, dur, 0)])
    if facecam_rect and layout in ("auto", "split", "crop"):
        fx, fy, fw_, fh_ = facecam_rect
        cam = fit_rect((fx * sw, fy * sh, fw_ * sw, fh_ * sh), out_w / TOP_H, sw, sh)
        return _split_plan(cam, sw, sh, out_w, out_h, "facecam from profile")
    if layout == "blur_fit":
        return Plan("blur_fit", sw, sh)
    try:
        faces, frames = detect_faces(path, start, dur, sw, sh)
    except Exception:  # noqa: BLE001
        faces, frames = [], np.zeros((0, 1, 1))
    c = classify(faces)
    crop_w = _ev(sh * out_w / out_h)
    bounds = [0.0] + [s - start for s in (scenes or []) if 0 < s - start < dur] + [dur]

    # Movies / series: no facecams and no stacking - follow the main actor in each shot,
    # and show the scene over a blurred background when nobody is on screen.
    if layout == "movie":
        if c["kind"] in ("single", "duo") and c["hit"] > 0.25:
            pts = [(t, b[0][0]) for t, b in faces if b]
            return Plan("crop", sw, sh, _per_shot(pts, bounds, crop_w, sw), note="follows the actor")
        return Plan("blur_fit", sw, sh, zoom=1.25, note="no one on screen: scene over blur")

    # Two people side by side -> stack them
    if layout in ("auto", "crop", "duo") and c["kind"] == "duo" and len(bounds) <= 4:
        left = [min(p[:2], key=lambda b: b[0]) for p in c["pairs"]]
        right = [max(p[:2], key=lambda b: b[0]) for p in c["pairs"]]
        aspect = out_w / (out_h / 2)
        med = lambda L, k: float(np.median([b[k] for b in L]))  # noqa: E731
        top = _rect_around(med(left, 0), med(left, 1), med(left, 2), aspect, sw, sh, 3.6)
        bot = _rect_around(med(right, 0), med(right, 1), med(right, 2), aspect, sw, sh, 3.6)
        return Plan("duo", sw, sh, cam_rect=top, game_rect=bot)

    if c["kind"] == "single" and c["hit"] > 0.3 and layout in ("auto", "split"):
        fs = c["faces"]
        cx = np.median([f[0] for f in fs]); cy = np.median([f[1] for f in fs])
        fw = np.median([f[2] for f in fs])
        spread = np.std([f[0] for f in fs]) / sw
        small = fw < sw * 0.13
        cornerish = (cx < sw * 0.33 or cx > sw * 0.67) or (cy > sh * 0.6 or cy < sh * 0.3)
        # A facecam is a small overlay that stays put in a corner. A big or moving face is
        # the content itself (IRL / vlog camera): follow it full screen, never split.
        if (small and cornerish and spread < 0.05) or (layout == "split" and small):
            cam = _rect_around(cx, cy, fw, out_w / TOP_H, sw, sh)
            return _split_plan(cam, sw, sh, out_w, out_h, "facecam detected")
        if facecam_required or layout == "auto":
            pts = [(t, b[0][0]) for t, b in faces if b]
            return Plan("crop", sw, sh, _per_shot(pts, bounds, crop_w, sw),
                        note="IRL camera: follows the streamer (no facecam overlay)")

    if facecam_required and layout in ("auto", "split", "crop"):
        # A streamer profile: never crop the facecam away. Keep the whole frame instead.
        msg = ("FACECAM NOT FOUND: kept the whole frame so the facecam stays visible. Set it once "
               "with: python -m clipszone.facecam PROFILE VIDEO")
        log.warning(msg)
        return Plan("blur_fit", sw, sh, note=msg)

    if c["kind"] in ("single", "duo") and c["hit"] > 0.15 and layout in ("auto", "crop"):
        pts = [(t, b[0][0]) for t, b in faces if b]
        return Plan("crop", sw, sh, _per_shot(pts, bounds, crop_w, sw))

    if layout == "crop":                              # no faces: follow the action
        fps = 2.0
        pts = motion_centres(frames, fps, sw) if len(frames) > 2 else []
        if pts:
            return Plan("crop", sw, sh, _per_shot(pts, bounds, crop_w, sw))
        return Plan("crop", sw, sh, [(0, dur, _ev((sw - crop_w) / 2))])
    # Nothing to follow: letterbox, but zoomed in so the picture isn't a thin strip.
    return Plan("blur_fit", sw, sh, zoom=1.3 if layout == "auto" else 1.0)
