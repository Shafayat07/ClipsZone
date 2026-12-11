"""Shot-change detection with ffmpeg (used to snap cuts and reframe per shot)."""
from __future__ import annotations

import pathlib
import re
import subprocess


def detect_scenes(path: pathlib.Path, start: float = 0, end: float | None = None,
                  threshold: float = 0.32) -> list[float]:
    cmd = ["ffmpeg", "-nostdin", "-v", "info", "-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-to", f"{end:.3f}"]
    cmd += ["-i", str(path), "-an", "-vf",
            f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    times = [float(m) + start for m in re.findall(r"pts_time:([\d.]+)", res.stderr)]
    return sorted(times)
