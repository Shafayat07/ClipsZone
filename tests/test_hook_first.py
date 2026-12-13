"""Hook-first mode: open on the payoff, rewind to the set-up, end where the clip began."""
import subprocess

import numpy as np

from clipszone import render, styles
from clipszone.pipeline import map_time
from clipszone.reframe import Plan
from clipszone.scoring import Candidate, hook_first


def _words(a, b, step=0.5):
    return [{"w": f"w{i}", "s": a + i * step, "e": a + i * step + 0.4}
            for i in range(int((b - a) / step))]


def test_hook_first_reorders_and_loops():
    c = Candidate(100.0, 130.0, 120.0, 1.0, {})
    assert hook_first(c, _words(95, 140), 13, 19)
    a, b = c.teaser
    assert a == 119.7 and 121.2 <= b <= 122.6           # opens 0.3 s before the peak
    assert c.end == b and b - c.start <= 19               # payoff ends the source span
    assert a - c.start >= 2                               # real set-up after the rewind
    # output order: teaser, then set-up that ends exactly where the teaser started
    keep = [(a - c.start, b - c.start), (0.0, a - c.start)]
    assert map_time(a - c.start, keep) == 0.0             # frame 1 = peak - 0.3
    assert abs(sum(y - x for x, y in keep) - (b - c.start)) < 1e-6


def test_hook_first_needs_set_up():
    c = Candidate(10.0, 25.0, 10.5, 1.0, {})
    assert not hook_first(c, [], 13, 19, lo=10.0)
    assert c.teaser is None and (c.start, c.end) == (10.0, 25.0)


def _frame(path, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
                          "-vf", "scale=32:32", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).astype(float)


def test_render_out_of_order_ranges(tmp_path):
    src = tmp_path / "s.mp4"
    # brightness rises with time, so each moment has its own grey level
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=c=black:s=320x568:r=30:d=10,format=gray,geq=lum='T*25'",
                    "-f", "lavfi", "-i", "sine=440:d=10", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    st = styles.get_style("streamer")
    st.grade = st.push_in = 0
    st.zoom_punch = st.flash = st.shake = st.progress_bar = False
    out = tmp_path / "o.mp4"
    render.render_clip(src, out, 0, 9, Plan("crop", 320, 568, [(0, 9, 0)]), st, None, [], None,
                       keep=[(7.0, 9.0), (1.0, 7.0)], music=None)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert abs(dur - 8.0) < 0.2
    first, after_rewind = _frame(out, 0.05).mean(), _frame(out, 2.2).mean()
    assert first > after_rewind + 80                      # opens bright (t=7), then rewinds (t=1)


def test_hook_first_option_reaches_style():
    from clipszone.pipeline import style_overrides
    s = styles.get_style("podcast", style_overrides({"hook_first": True}))
    assert s.hook_first and not styles.get_style("podcast").hook_first
    # streamer clips open on the hook by default (flash-forward); the option turns it off
    assert styles.get_style("streamer").hook_first
    assert not styles.get_style("streamer", style_overrides({"hook_first": False})).hook_first


def test_flash_forward_keeps_the_payoff():
    c = Candidate(100, 125, 118, 1.0)
    assert hook_first(c, _words(95, 140), 18, 40, flash=True)
    a, b = c.teaser
    assert abs(a - 117.7) < 0.01 and b - a <= 2.0           # 2 s flash of the moment
    assert c.end >= 121                                    # ...then the moment plays in full
    assert c.start <= 108                                  # with its set-up before it
