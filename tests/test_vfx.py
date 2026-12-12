"""Edit effects: push-in, eased punch zoom, impact shake/flash and colour grade."""
import subprocess

from clipszone import render, styles
from clipszone.reframe import Plan


def test_effects_follow_the_style():
    st = styles.get_style("streamer")
    fx = render.motion_fx(st, [4.0], 4.0, 10, 1080, 1920)
    assert "eval=frame" in fx and "sin(t*95)" in fx and "brightness=" in fx and "unsharp" in fx
    st.flash = st.shake = st.zoom_punch = False
    st.push_in = 0
    st.grade = 0
    st.vignette, st.fade_out = False, 0
    assert render.motion_fx(st, [4.0], 4.0, 10, 1080, 1920) == ""
    pod = styles.get_style("podcast")
    fx = render.motion_fx(pod, [5.0], None, 20, 1080, 1920)
    assert "sin(" not in fx and "brightness" not in fx and "scale=" in fx


def test_render_with_effects_keeps_size_and_length(tmp_path):
    src = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6",
                    "-f", "lavfi", "-i", "sine=440:d=6", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", str(src)], check=True)
    out = tmp_path / "o.mp4"
    render.render_clip(src, out, 0, 5, Plan("blur_fit", 640, 360), styles.get_style("edit"),
                       None, [2.0, 3.5], 2.0, music=None)
    w, h, d = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height:format=duration", "-of", "csv=p=0:s=,", str(out)],
                             capture_output=True, text=True).stdout.replace("\n", ",").split(",")[:3]
    assert (int(w), int(h)) == (1080, 1920) and abs(float(d) - 5) < 0.2


def test_60fps_only_when_the_source_has_it(tmp_path):
    st = styles.get_style("streamer", {"fps": 60})
    for rate, want in ((60, 60), (30, 30)):
        src = tmp_path / f"s{rate}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s=320x180:r={rate}:d=1", "-c:v", "libx264", "-preset", "ultrafast",
                        str(src)], check=True)
        assert render.output_fps(st, src) == want
    assert render.output_fps(styles.get_style("streamer"), src) == 30


def test_streamer_censors_by_default():
    from clipszone import profiles
    assert styles.get_style("streamer").censor
    assert not styles.get_style("podcast").censor
    g = styles.get_style("streamer", {}, profiles.get("gtaplay"))
    assert g.censor and g.fps == 60 and g.facecam_required
