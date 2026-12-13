"""Annotations: the red circle and arrow clippers draw on the thing to look at.

motion_point() finds where the action is at a moment: the spot that changes the most
between frames once the camera's own movement is taken out. It only answers when the
action is in one place; a walking camera or a busy scene gives None, so no circle lands
on a random spot. to_output() maps a source pixel to the vertical frame through the
reframe plan, and mark_png() draws the circle + arrow overlay.
"""
from __future__ import annotations

import logging
import pathlib
import subprocess

import numpy as np

from . import config
from .reframe import Plan

log = logging.getLogger("clipszone")

SMALL_W = 160          # analysis width
CONCENTRATION = 0.3    # share of the motion that must sit around the hot spot


def hot_spot(frames: np.ndarray) -> tuple[float, float] | None:
    """(x, y) as fractions of the frame where motion concentrates, or None.
    `frames`: (n, h, w) grayscale."""
    if frames.shape[0] < 3:
        return None
    import cv2
    diff = np.abs(np.diff(frames.astype(np.float32), axis=0))
    # camera movement / lighting changes move everything a little: remove the common part
    diff = np.maximum(0.0, diff - np.median(diff, axis=(1, 2), keepdims=True) * 1.5)
    heat = cv2.GaussianBlur(diff.sum(axis=0), (0, 0), 6)
    bh, bw = max(1, heat.shape[0] // 25), max(1, heat.shape[1] // 25)
    heat[:bh], heat[-bh:], heat[:, :bw], heat[:, -bw:] = 0, 0, 0, 0   # frame edges / borders
    total = float(heat.sum())
    if total <= 1e-3:
        return None
    h, w = heat.shape
    y, x = np.unravel_index(int(np.argmax(heat)), heat.shape)
    r = int(max(h, w) * 0.14)
    near = float(heat[max(0, y - r):y + r, max(0, x - r):x + r].sum())
    if near / total < CONCENTRATION:
        return None
    return (x + 0.5) / w, (y + 0.5) / h


def motion_point(src: pathlib.Path, t: float, before: float = 0.6, after: float = 0.3,
                 src_w: int = 0, src_h: int = 0) -> tuple[float, float] | None:
    """Source pixel (x, y) of the action around time `t` of `src`, or None."""
    if src_w <= 0 or src_h <= 0:
        return None
    h = int(round(SMALL_W * src_h / src_w / 2)) * 2
    try:
        raw = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t - before):.3f}",
             "-t", f"{before + after:.3f}", "-i", str(src), "-an",
             "-vf", f"fps=10,scale={SMALL_W}:{h},format=gray", "-f", "rawvideo", "-"],
            capture_output=True, check=True, timeout=60).stdout
    except (subprocess.SubprocessError, OSError) as e:
        log.debug("motion_point: %s", e)
        return None
    n = len(raw) // (SMALL_W * h)
    if n < 3:
        return None
    spot = hot_spot(np.frombuffer(raw[:n * SMALL_W * h], np.uint8).reshape(n, h, SMALL_W))
    return (spot[0] * src_w, spot[1] * src_h) if spot else None


def to_output(plan: Plan, x: float, y: float, t: float, W: int = config.OUT_W,
              H: int = config.OUT_H) -> tuple[int, int] | None:
    """Source pixel -> output pixel at clip time `t`, through the reframe plan (None when
    the point is cropped out or the layout stacks two pictures)."""
    sw, sh = plan.src_w, plan.src_h
    if plan.layout == "crop":
        crop_w = int(sh * W / H) // 2 * 2
        if crop_w > sw:
            return None
        segs = plan.crop_segments or [(0, 1e9, (sw - crop_w) // 2)]
        xl = next((s[2] for s in segs if s[0] <= t < s[1]), segs[-1][2])
        ox, oy = (x - xl) * W / crop_w, y * H / sh
    elif plan.layout == "blur_fit":
        k = W * max(plan.zoom, 1.0) / sw
        ox = x * k - (W * max(plan.zoom, 1.0) - W) / 2
        oy = (H - sh * k) / 2 + y * k
    else:
        return None
    if not (0.06 * W <= ox <= 0.94 * W and 0.08 * H <= oy <= 0.92 * H):
        return None
    return int(ox), int(oy)


def mark_png(radius: int = 120) -> pathlib.Path:
    """Red circle with an arrow coming in from the top right, on a transparent square of
    side 4 * radius (the circle is in the middle)."""
    out = config.DATA_DIR / "marks" / f"circle_arrow_{radius}.png"
    if out.exists():
        return out
    import cv2
    side = radius * 4
    img = np.zeros((side, side, 4), np.uint8)
    c = side // 2
    red, white = (40, 40, 235, 255), (255, 255, 255, 255)
    th = max(8, radius // 9)
    cv2.circle(img, (c, c), radius, white, th + 8, cv2.LINE_AA)
    cv2.circle(img, (c, c), radius, red, th, cv2.LINE_AA)
    tip = (int(c + radius * 0.78), int(c - radius * 0.78))
    tail = (side - th * 2, th * 2)
    cv2.arrowedLine(img, tail, tip, white, th + 8, cv2.LINE_AA, tipLength=0.32)
    cv2.arrowedLine(img, tail, tip, red, th, cv2.LINE_AA, tipLength=0.3)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    return out


def mark_overlay(pos: tuple[int, int], start: float, end: float, radius: int = 120) -> dict:
    """An overlay entry (render_clip `overlays`) circling output pixel `pos`."""
    side = radius * 4
    return {"png": str(mark_png(radius)), "start": round(start, 3), "end": round(end, 3),
            "x": pos[0] - side // 2, "y": pos[1] - side // 2, "size": side}
