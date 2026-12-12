"""Music beds: deterministic picks, license credits, tracking, loud warning when empty."""
import subprocess

import pytest

from clipszone import config, music, pipeline
from clipszone.scoring import Candidate


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MUSIC_DIR", tmp_path)
    (tmp_path / "phonk").mkdir()
    (tmp_path / "empty").mkdir()
    for n in ("b_track.mp3", "a_track.mp3", "c_track.wav"):
        (tmp_path / "phonk" / n).write_bytes(b"x")
    (tmp_path / "phonk" / "LICENSES.txt").write_text(
        "a_track.mp3: Artist A - CC BY 4.0\n"
        "b_track | Artist B (uppbeat.io) - free with credit\n\n"
        "c_track.wav\n\"Third\" by Artist C\nLicensed under CC BY 4.0\n", encoding="utf-8")
    return tmp_path


def test_pick_is_deterministic_and_rotates(lib):
    a = [music.pick("phonk", "video1", i).path.name for i in range(3)]
    assert a == [music.pick("phonk", "video1", i).path.name for i in range(3)]   # stable
    assert len(set(a)) == 3                                                     # rotates
    assert music.pick("empty", "video1") is None and music.pick("", "x") is None


def test_license_credits(lib):
    got = {music.pick("phonk", "s", i).path.name: music.pick("phonk", "s", i).credit for i in range(3)}
    assert got["a_track.mp3"] == "Artist A - CC BY 4.0"
    assert got["b_track.mp3"] == "Artist B (uppbeat.io) - free with credit"
    assert got["c_track.wav"] == '"Third" by Artist C Licensed under CC BY 4.0'


def test_missing_warning(lib):
    assert music.missing_warning("phonk") is None and music.missing_warning("") is None
    assert "NO MUSIC" in music.missing_warning("empty")
    assert "doesn't exist" in music.missing_warning("nope")


def test_upload_text_has_credit(lib):
    c = Candidate(0, 10, 5, 1, {}, title="T", caption="T\n\n#shorts")
    t = music.pick("phonk", "s", 0)
    txt = pipeline.upload_text(c, t)
    assert f"Music: {t.name} - {t.credit}" in txt and "MUSIC:\n" in txt
    assert "MUSIC:\nnone" in pipeline.upload_text(c, None)


@pytest.mark.slow
def test_pipeline_records_track_and_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "WHISPER_MODEL", "off")
    monkeypatch.setattr(config, "MUSIC_DIR", tmp_path / "music")
    (tmp_path / "jobs").mkdir()
    (tmp_path / "music" / "phonk").mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=30",
                    str(tmp_path / "music" / "phonk" / "beat.mp3")], check=True)
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=60",
                    "-f", "lavfi", "-i", "sine=f=440:d=60", "-filter_complex",
                    "[1:a]volume='0.02+0.9*between(t,30,33)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                           {"style": "edit", "n_clips": 1, "music": "phonk"})
    job = pipeline.run_job(job)
    assert job["status"] == "done", job.get("error")
    clip = job["clips"][0]
    assert clip["music"]["file"] == "beat.mp3"
    txt = (pipeline.job_dir(job["id"]) / clip["txt"]).read_text(encoding="utf-8")
    assert "beat.mp3" in txt and "LICENSES.txt" in txt          # credit missing -> says so
    job2 = pipeline.run_job(pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                                             {"style": "edit", "n_clips": 1, "music": "sad"}))
    # empty mood folder: warned, and ClipsZone's own generated track is used instead
    assert any("NO MUSIC" in w for w in job2["warnings"])
    m = job2["clips"][0]["music"]
    assert m["generated"] and m["mood"] == "sad" and "no copyright" in m["credit"]
    monkeypatch.setattr(config, "GENERATE_MUSIC", False)
    job3 = pipeline.run_job(pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                                             {"style": "edit", "n_clips": 1, "music": "sad"}))
    assert job3["clips"][0]["music"] is None


def test_generated_tracks_loop_on_the_beat(tmp_path, monkeypatch):
    from clipszone import musicgen
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    for mood in musicgen.MOODS:
        x, bpm, bars = musicgen.render(mood, 1)
        assert abs(len(x) / musicgen.SR - bars * 4 * 60 / bpm) < 0.01      # whole bars: loops cleanly
        assert 0.85 < abs(x).max() <= 0.91 and (x ** 2).mean() > 0.003       # not silent, not clipped
    a, b = musicgen.render("phonk", 0)[0], musicgen.render("phonk", 1)[0]
    assert len(a) != len(b) or not (a == b).all()                            # variants differ
    g = musicgen.track("funny", 2)
    assert g.path.exists() and g.bpm > 100 and len(g.beats) == g.bars * 4
    assert musicgen.track("funny", 2).path == g.path                         # cached


def test_mood_is_picked_from_the_clip(lib, monkeypatch):
    monkeypatch.setattr(config, "GENERATE_MUSIC", True)
    assert music.choose_mood("auto", "bro what 💀 lmao he fell", "chill") == "funny"
    assert music.choose_mood("auto", "i miss you, goodbye 💔", "") == "sad"
    assert music.choose_mood("auto", "the weather is nice", "chill") == "chill"
    assert music.choose_mood("auto", "insane clutch", "", energy=0.9) == "hype"
    assert music.choose_mood("auto", "lol lmao 💀", "", allowed=("sad",)) == ""
    assert music.choose_mood("phonk", "i miss you goodbye 💔") == "phonk"          # fixed mood wins
    assert music.select("phonk", "s", 0).path.parent.name == "phonk"               # your tracks first
