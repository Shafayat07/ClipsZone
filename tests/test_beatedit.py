"""skslayed beat edits: beat tracking, the beat plan, and a full render."""
import json
import subprocess

import pytest

from clipszone import beatedit, config, pipeline, styles
from clipszone.signals.music import beat_times


def _kick(path, bpm=140, secs=30):
    period = 60 / bpm
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='0.9*sin(2*PI*55*t)*exp(-25*mod(t-0.1\\,{period}))*gte(t\\,0.1)':s=44100:d={secs}",
                    str(path)], check=True)
    return path


def test_beat_tracker_finds_tempo_and_phase(tmp_path):
    bpm, beats = beat_times(_kick(tmp_path / "k.wav"))
    assert abs(bpm - 140) < 3
    true = [0.1 + k * 60 / 140 for k in range(60)]
    assert all(min(abs(b - t) for t in true) < 0.05 for b in beats[:20])


def test_plan_is_on_the_beat_and_within_length():
    beats = [0.1 + i * 60 / 140 for i in range(80)]
    e = beatedit.plan(100, 140, 130, 140, beats, [112.3, 118.9], [60 + i * 3 for i in range(7)],
                      min_len=13, max_len=19, hook_first=True)
    b = 60 / 140
    assert 13 <= e.length <= 19
    assert all(abs(c / b - round(c / b)) < 0.01 for c in e.cuts)        # every cut on a beat
    speeds = [k[2] for k in e.keep]
    assert 0.5 in speeds and 0.0 in speeds                               # slow-mo + freeze
    assert 5 <= sum(1 for s in speeds if s == 0.6) <= 7                  # sigma tail shots
    assert e.punch_at < e.tail_at < e.length
    assert e.keep[0][0] + e.lo == pytest.approx(130 - 0.25 * b, abs=0.01)  # opens on the punchline
    short = beatedit.plan(100, 140, 130, 140, beats, [], [], min_len=13, max_len=19, hook_first=False)
    assert short.tail_at is None and 13 <= short.length <= 19


def test_skslayed_preset():
    s = styles.get_style("skslayed")
    assert s.layout == "crop" and s.mute_source and s.beat_edit and not s.captions
    assert (s.min_len, s.max_len, s.hard_cap) == (13, 19, 20) and s.music_mood == "phonk"


@pytest.mark.slow
def test_skslayed_full_render(tmp_path, monkeypatch):
    from clipszone import cli
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "WHISPER_MODEL", "off")
    monkeypatch.setattr(config, "MUSIC_DIR", tmp_path / "music")
    monkeypatch.setattr(config, "FACE_MATCH_DOWNLOAD", False)
    (tmp_path / "jobs").mkdir()
    (tmp_path / "music" / "phonk").mkdir(parents=True)
    _kick(tmp_path / "music" / "phonk" / "beat.wav")
    src = tmp_path / "movie.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=70",
                    "-f", "lavfi", "-i", "sine=f=300:d=70", "-filter_complex",
                    "[1:a]volume='0.02+0.9*between(t,40,42)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
    assert cli.main([str(src), "--clips", "1", "--style", "skslayed", "--out", str(tmp_path / "out")]) == 0
    job = pipeline.load_job(pipeline.list_jobs()[0]["id"])
    c = job["clips"][0]
    assert 13 <= c["out_length"] <= 20 and c["beat_edit"]["bpm"] == pytest.approx(140, abs=3)
    out = pipeline.job_dir(job["id"]) / c["file"]
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                       "stream=codec_type,width,height:format=duration", "-of", "json",
                                       str(out)], capture_output=True, text=True).stdout)
    v = [s for s in probe["streams"] if s["codec_type"] == "video"][0]
    assert (v["width"], v["height"]) == (1080, 1920)
    assert abs(float(probe["format"]["duration"]) - c["out_length"]) < 0.3
