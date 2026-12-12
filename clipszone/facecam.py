"""Find a streamer's facecam once and save it in a channel profile.

    python -m clipszone.facecam gtaplay path/to/stream.mp4
    python -m clipszone.facecam gtaplay path/to/stream.mp4 --rect 0.02,0.05,0.25,0.3

Without --rect it samples the video, finds where a small face keeps appearing
(the facecam), prints the rectangle and saves it as `facecam_rect` in
profiles/<profile>.json. Values are fractions of the frame: x, y, width, height.
Every clip for that profile then keeps exactly that box on top of the split layout,
even when the streamer looks away and no face is detected.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

import numpy as np

from . import profiles
from .reframe import detect_faces, probe


def find_rect(path: pathlib.Path, samples: int = 6, span: float = 20.0) -> tuple | None:
    """Look at a few spread-out stretches of the video and return the facecam box (0..1)."""
    info = probe(path)
    sw, sh, dur = info["w"], info["h"], info["duration"] or span
    boxes = []
    for k in range(samples):
        start = max(0.0, (dur - span) * (k + 0.5) / samples)
        faces, _ = detect_faces(path, start, min(span, dur), sw, sh)
        boxes += [b[0] for _, b in faces if b]
    if len(boxes) < 3:
        return None
    a = np.array(boxes)                         # cx, cy, w, h (pixels)
    cx, cy, fw = np.median(a[:, 0]), np.median(a[:, 1]), np.percentile(a[:, 2], 80)
    near = np.hypot(a[:, 0] - cx, a[:, 1] - cy) < fw
    if near.mean() < 0.5:                       # face moves around: not a fixed facecam
        return None
    w, h = min(sw, fw * 3.2), min(sh, fw * 3.6)  # a webcam frame is ~3x the face
    x = float(np.clip(cx - w / 2, 0, sw - w)); y = float(np.clip(cy - h * 0.45, 0, sh - h))
    return tuple(round(v, 4) for v in (x / sw, y / sh, w / sw, h / sh))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile")
    ap.add_argument("video", nargs="?", help="a stream VOD or clip from this streamer")
    ap.add_argument("--rect", help="set it by hand: x,y,w,h as fractions (0..1)")
    ap.add_argument("--clear", action="store_true", help="remove the saved facecam")
    a = ap.parse_args(argv)
    prof = profiles.get(a.profile)
    if a.clear:
        rect = None
    elif a.rect:
        rect = tuple(float(v) for v in a.rect.split(","))
        if len(rect) != 4 or not all(0 <= v <= 1 for v in rect) or rect[2] <= 0 or rect[3] <= 0:
            ap.error("--rect needs 4 numbers between 0 and 1: x,y,w,h")
    elif a.video:
        rect = find_rect(pathlib.Path(a.video))
        if rect is None:
            print("No fixed facecam found. Set it by hand with --rect x,y,w,h", file=sys.stderr)
            return 1
    else:
        ap.error("give a video, --rect or --clear")
    if rect is None:
        prof.overrides.pop("facecam_rect", None)
    else:
        prof.overrides["facecam_rect"] = list(rect)
    profiles.save(prof)
    print(f"{prof.key}: facecam_rect = {rect}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
