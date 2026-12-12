"""Optional original voiceover: script, placement, ducking, engines missing, real Kokoro."""
import pathlib
import subprocess

import numpy as np
import pytest

from clipszone import pipeline, render, styles
from clipszone import voiceover as vo
from clipszone.reframe import Plan
from clipszone.scoring import Candidate


def _tone_wav(path, secs=1.0):
    t = np.arange(int(24000 * secs)) / 24000
    vo._write_wav(path, 0.3 * np.sin(2 * np.pi * 220 * t), 24000)
    return path


def _adur(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                 "stream=duration", "-of", "csv=p=0", str(path)],
                                capture_output=True, text=True).stdout)


def test_script_is_short_deterministic_and_uses_context():
    a = vo.write_script("funny", "xQc", "Elden Ring", "seed1")
    assert a == vo.write_script("funny", "xQc", "Elden Ring", "seed1")
    assert set(a) == {"hook", "context", "payoff"}
    assert "xQc" in a["context"] and "Elden Ring" in a["context"]
    assert all(len(v.split()) <= 9 for v in a.values())
    assert "{" not in vo.write_script("other", "", "", "x")["context"]


def test_placement_never_overlaps_or_runs_off():
    lines = {"hook": "a", "context": "b", "payoff": "c"}
    durs = {"hook": 1.2, "context": 1.5, "payoff": 1.0}
    placed = vo.place(lines, durs, 16.0, 0.0, 12.0)
    assert [k for k, _ in placed] == ["hook", "context", "payoff"]
    spans = [(at, at + durs[k]) for k, at in placed]
    assert all(b1 <= a2 for (_, b1), (a2, _) in zip(spans, spans[1:]))
    assert dict(placed)["payoff"] + 1.0 <= 12.0                 # said before the payoff lands
    hf = dict(vo.place(lines, durs, 16.0, 2.0, None))           # hook-first
    assert hf["context"] >= 2.0 and hf["payoff"] + 1.0 <= 16.0  # context after the rewind
    assert len(vo.place(lines, {"hook": 5, "context": 5, "payoff": 5}, 8.0, 0, None)) == 1


def test_missing_engine_warns_and_renders_without(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPSZONE_VOICES", str(tmp_path / "none"))
    monkeypatch.setattr(vo, "_piper_cmd", lambda: None)
    st = styles.get_style("streamer", {"voiceover": "auto"})
    job = {"id": "j", "video": {"channel": "xQc", "title": "Elden Ring"}}
    c = Candidate(10, 25, 20, 1, {}, category="funny")
    info, parts = pipeline.make_voiceover(job, c, st, tmp_path, "clip_01", 15, 0, 9)
    assert info is None and parts == []
    assert job["warnings"][0].startswith("VOICEOVER OFF")


def test_voiceover_is_mixed_and_audio_runs_full_length(tmp_path, monkeypatch):
    monkeypatch.setattr(vo, "resolve", lambda e: "kokoro")
    monkeypatch.setattr(vo, "synth", lambda text, out, *a: vo.wav_duration(_tone_wav(out, 1.0)))
    st = styles.get_style("streamer", {"voiceover": "kokoro"})
    job = {"id": "j", "video": {"channel": "xQc", "title": "Elden Ring"}}
    c = Candidate(0, 9, 7.3, 1, {}, category="funny")
    info, parts = pipeline.make_voiceover(job, c, st, tmp_path, "clip_01", 8.0, 2.0, None)
    assert info["engine"] == "kokoro" and len(parts) >= 2
    src = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=10", "-c:v", "libx264", "-preset", "ultrafast",
                    str(src)], check=True)
    out = tmp_path / "o.mp4"
    render.render_clip(src, out, 0, 9, Plan("blur_fit", 640, 360), st, None, [0.3], 0.3,
                       keep=[(7.0, 9.0), (0.0, 7.0)], music=None, voiceover=parts)
    assert abs(_adur(out) - 9.0) < 0.15        # the clip's own audio continues after the teaser


def test_vo_option_reaches_style():
    assert pipeline.style_overrides({"voiceover": "off"})["voiceover"] == ""
    assert styles.get_style("streamer", pipeline.style_overrides({"voiceover": "piper"})).voiceover == "piper"
    assert styles.get_style("streamer").voiceover == ""          # off by default


@pytest.mark.skipif(vo.resolve("kokoro") is None, reason="Kokoro model not installed")
def test_real_kokoro(tmp_path):
    d = vo.synth("Wait, what just happened?", tmp_path / "k.wav", "kokoro")
    assert 0.6 < d < 4
