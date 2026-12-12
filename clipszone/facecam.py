r"""Find a streamer's facecam once and save it in a channel profile.

    python -m clipszone.facecam gtaplay "https://www.youtube.com/watch?v=VIDEO_ID"
    python -m clipszone.facecam gtaplay C:\Users\you\Videos\stream.mp4
    python -m clipszone.facecam gtaplay --rect 0.72,0.04,0.26,0.3

A YouTube link (a stream or long video of that streamer) is fine: only 3 minutes from
the middle are downloaded.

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

from . import config, profiles, youtube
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


def _get_video(src: str) -> pathlib.Path:
    """A local file, or 3 minutes from the middle of a YouTube video."""
    if youtube.is_youtube_url(src):
        info = youtube.fetch_info(src, with_comments=False)
        dur = float(info.get("duration") or 600)
        mid = max(0.0, dur * 0.4)
        out = config.DATA_DIR / "facecam" / f"{info.get('id', 'video')}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading 3 minutes of \"{info.get('title', src)}\" to find the facecam...")
        return youtube.download_section(src, out, mid, min(dur, mid + 180))
    path = pathlib.Path(src).expanduser()
    if not path.is_file():
        raise FileNotFoundError(
            f"Video not found: {src}\nGive the full path of a video file of this streamer "
            "(e.g. C:\\Users\\you\\Videos\\stream.mp4), or a YouTube link to one of their streams.")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile")
    ap.add_argument("video", nargs="?",
                    help="a YouTube link or a video file of this streamer (with the facecam showing)")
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
        try:
            path = _get_video(a.video)
        except (FileNotFoundError, RuntimeError) as e:
            print(e, file=sys.stderr)
            return 1
        rect = find_rect(path)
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
