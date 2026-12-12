"""The funny/hype edit layer: impact freeze, instant replay, viewer quotes, user SFX."""
import subprocess

import numpy as np

from clipszone import config, fx, pipeline, sfx
from clipszone.scoring import Candidate
from clipszone.styles import get_style


def _out(keep):
    return sum((k[1] - k[0]) / (k[2] if len(k) > 2 and k[2] else 1.0) for k in keep)


def test_impact_freezes_then_replays_in_slow_motion():
    keep, info = fx.add_impact([(0.0, 20.0)], 8.0)
    assert info["impact"] == 8.0
    assert keep[0] == (0.0, 8.0) and keep[1] == (8.0, 8.0 + fx.FREEZE, 0.0)
    r = [k for k in keep if len(k) > 2 and k[2] == fx.REPLAY_SPEED][0]
    assert r[0] == 8.0 - fx.REPLAY_BEFORE and r[1] == 8.0 + fx.REPLAY_AFTER
    r0, r1 = info["replay"]
    assert abs(r0 - (8.0 + fx.FREEZE + fx.REACTION)) < 1e-6
    assert abs(_out(keep) - (20 + fx.FREEZE + (r1 - r0))) < 0.01      # replay times are rounded
    # the first time the moment plays is what captions follow, not the replay
    assert abs(pipeline.map_time(9.0, keep) - (9.0 + fx.FREEZE)) < 1e-6
    assert pipeline.map_time(15.0, keep) > r1


def test_no_impact_when_the_peak_is_cut_out_and_trim():
    keep = [(0.0, 5.0), (10.0, 15.0)]
    assert fx.add_impact(keep, 7.0) == (keep, None)
    t = fx.trim_to([(0, 10), (10, 10.5, 0.0), (5, 8, 0.5)], 12.0)
    assert abs(_out(t) - 12.0) < 1e-6 and t[-1] == (5, 5 + 1.5 * 0.5, 0.5)


def test_viewer_quotes_and_hook():
    comments = [{"text": "the grandma defense at 0:12 is crazy 😭", "like_count": 8200, "author": "@a"},
                {"text": "0:06 bro really thought he was LeBron 💀", "like_count": 15400, "author": "@b"},
                {"text": "look at him at 3:00 lol", "like_count": 99999},           # outside clip
                {"text": "0:07 https://spam.example", "like_count": 5}]
    qs = fx.quotes(comments, 0, 20)
    assert [q["text"] for q in qs] == ["bro really thought he was LeBron 💀", "the grandma defense is crazy 😭"]
    assert qs[0]["t"] == 6.0 and qs[0]["author"] == "b"
    assert fx.hook_from_quotes(qs) == "bro really thought he was LeBron 💀"
    assert fx.hook_from_quotes([{"text": "x" * 80}]) == ""


def test_edit_layer_keeps_the_big_moment_clear():
    c = Candidate(100.0, 120.0, 106.0, 1.0)
    c.quotes = [{"t": 106.0, "text": "he flew", "likes": 10, "author": "a"}]
    c.chat = {"cause": 106.0, "msgs": [("u", "W")] * 8, "label": "CHAT : w"}
    keep, extra = pipeline.edit_layer(c, [(0.0, 20.0)], get_style("streamer"), 50, False, 100.0)
    r1 = extra["tags"][0]["end"]
    assert extra["impact"] == 6.0 and extra["tags"][0]["text"] == "Replay"
    for item in [extra["chat"]] + extra["quotes"]:
        assert item["start"] >= r1                         # after the replay, not on top of it
    assert not (extra["quotes"][0]["start"] < extra["chat"]["end"]
                and extra["chat"]["start"] < extra["quotes"][0]["end"])
    assert ("rewind" in [n for _, n in extra["sfx"]]) and ("pop" in [n for _, n in extra["sfx"]])


def test_your_own_sound_effects_replace_the_built_in_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_SFX_DIR", tmp_path)
    (tmp_path / "boom.mp3").write_bytes(b"x")
    paths = sfx.ensure_sfx()
    assert paths["boom"] == str(tmp_path / "boom.mp3") and paths["rewind"].endswith("rewind.wav")


def test_clip_without_speech_still_gets_the_full_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=480x270:r=30:d=30",
                    "-f", "lavfi", "-i", "anoisesrc=d=30:a=0.1", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "40", "-shortest", str(src)], check=True)
    style = get_style("streamer", {"story": False})
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "t"}, {})
    c = Candidate(2.0, 24.0, 10.0, 1.0, hook="bro really thought he was LeBron")
    c.quotes = [{"t": 9.0, "text": "bro really thought he was LeBron", "likes": 15400, "author": "a"}]
    curve = np.zeros(30); curve[10] = 1
    clip = pipeline.render_candidate(job, src, 0.0, c, [], curve, None, 0, style)
    out = pipeline.job_dir(job["id"]) / clip["file"]
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert clip["edit_fx"]["impact"] is not None and clip["edit_fx"]["replay"]
    assert clip["edit_fx"]["quotes"] == 1
    assert abs(dur - clip["out_length"]) < 0.3 and clip["out_length"] > 22 + fx.FREEZE
    assert any("no speech" in w for w in job["warnings"])
