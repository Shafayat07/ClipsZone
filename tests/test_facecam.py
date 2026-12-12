"""Facecam reliability: YuNet detector, manual facecam rectangle, required-facecam guard."""
import json
import shutil
import subprocess

import numpy as np
import pytest

from clipszone import config, facecam, profiles, reframe, styles


@pytest.fixture(scope="module")
def wide_video(tmp_path_factory):
    p = tmp_path_factory.mktemp("fc") / "wide.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6",
                    "-c:v", "libx264", "-preset", "ultrafast", str(p)], check=True)
    return p


def test_yunet_is_the_default_detector():
    assert config.FACE_DETECTOR == "yunet"
    assert config.YUNET_MODEL.exists()
    assert reframe._use_yunet()
    assert reframe._yunet_faces(np.zeros((270, 480, 3), np.uint8)) == []


def test_profile_facecam_rect_forces_split(wide_video):
    rect = (0.0, 0.0, 0.25, 0.3)
    p = reframe.plan(wide_video, 0, 5, "auto", facecam_rect=rect)
    assert p.layout == "split" and p.note == "facecam from profile"
    x, y, w, h = p.cam_rect
    assert x == 0 and y == 0 and w <= 640 and h <= 360
    assert abs(w / h - 1080 / reframe.TOP_H) < 0.05           # fills the top panel exactly
    assert w >= 0.25 * 640 - 2 and h >= 0.3 * 360 - 2          # never smaller than what was set


def test_required_facecam_never_crops_it_away(wide_video):
    p = reframe.plan(wide_video, 0, 5, "auto", facecam_required=True)
    assert p.layout == "blur_fit"                              # whole frame kept
    assert p.note.startswith("FACECAM NOT FOUND")
    plain = reframe.plan(wide_video, 0, 5, "auto")
    assert plain.note == ""


def test_fallback_letterbox_is_zoomed(wide_video):
    p = reframe.plan(wide_video, 0, 5, "auto")
    if p.layout == "blur_fit":
        assert p.zoom > 1.0
    assert reframe.plan(wide_video, 0, 5, "blur_fit").zoom == 1.0


def test_fit_rect_keeps_aspect_inside_frame():
    x, y, w, h = reframe.fit_rect((600, 300, 100, 50), 1.0, 640, 360)
    assert w == h and x + w <= 640 and y + h <= 360


def test_facecam_tool_saves_rect_to_profile(tmp_path, monkeypatch):
    src = config.PROFILES_DIR / "gtaplay.json"
    shutil.copy(src, tmp_path / "gtaplay.json")
    monkeypatch.setattr(config, "PROFILES_DIR", tmp_path)
    assert facecam.main(["gtaplay", "--rect", "0.7,0.05,0.28,0.32"]) == 0
    data = json.loads((tmp_path / "gtaplay.json").read_text(encoding="utf-8"))
    assert data["overrides"]["facecam_rect"] == [0.7, 0.05, 0.28, 0.32]
    s = styles.get_style("streamer", {}, profiles.get("gtaplay"))
    assert s.facecam_rect == (0.7, 0.05, 0.28, 0.32) and s.facecam_required
    assert facecam.main(["gtaplay", "--clear"]) == 0
    assert "facecam_rect" not in json.loads((tmp_path / "gtaplay.json").read_text(encoding="utf-8"))["overrides"]


def test_facecam_tool_explains_a_missing_file(capsys):
    assert facecam.main(["gtaplay", "path/to/their_stream.mp4"]) == 1
    assert "Video not found" in capsys.readouterr().err
