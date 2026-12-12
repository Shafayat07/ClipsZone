"""Story edits: multi-moment planning, chat card + label, glow captions, transitions."""
import subprocess

import numpy as np

from clipszone import captions, config, pipeline, story
from clipszone.render import motion_fx
from clipszone.scoring import Candidate
from clipszone.styles import get_style

LINES = ["we walking in the store right now chat", "look at this Michael Jackson album",
         "this is the biggest selling album of all time", "random stuff about the weather today",
         "chat wants me to buy the album for Rudy", "I am gonna secretly buy it for Rudy",
         "bro what is going on", "the album is crazy", "Rudy you got the Michael Jackson album",
         "aww thank you bro that is love", "okay we leaving now", "nothing happening here"]


def _words(n=40, t=5.0):
    words = []
    for k in range(n):
        for w in LINES[k % len(LINES)].split():
            words.append({"w": w, "s": round(t, 2), "e": round(t + 0.26, 2)})
            t += 0.3
        words[-1]["w"] += "."
        t += 1.4
    return words


def _chat(at):
    spam = ["buy for rudi", "BUY RUDI VINYL", "buy rudi", "W", "buy it for rudi", "buy for rudi",
            "jamal vape", "BUY FOR RUDY", "buy for rudy", "lol", "buy for rudi", "speed buy for rudi"]
    return [(at + i * 0.4 + story.CHAT_DELAY, f"user{i}", m) for i, m in enumerate(spam * 2)]


def test_chat_phrase_finds_what_chat_spams():
    assert story.chat_phrase(_chat(0)) == "buy for rudi"
    assert story.chat_phrase([(0, "a", m) for m in ["W", "W", "W W", "LMAO", "w speed"]]) == "w"
    assert story.chat_phrase([(0, "a", m) for m in ["hi", "hello there", "ok"]]) == ""


def test_story_plan_is_ordered_on_topic_and_within_length():
    words = _words()
    curve = np.zeros(187); curve[120:128] = 1.0
    sp = story.plan(124.0, 115, 135, words, curve, _chat(118), 186.3, 30, 55)
    segs = sp["segments"]
    assert 2 <= len(segs) <= story.MAX_MOMENTS
    assert all(a < b for a, b in segs) and all(x[1] <= y[0] for x, y in zip(segs, segs[1:]))
    assert any(a <= sp["core"][0] and sp["core"][1] <= b + 0.3 for a, b in segs)  # core kept
    assert 30 * 0.6 <= sp["length"] <= 55
    assert sp["chat"]["label"] == "CHAT : buy for rudi" and len(sp["chat"]["msgs"]) <= 11
    # a second story around the same peak may not reuse the first one's moments
    sp2 = story.plan(124.0, 115, 135, words, curve, None, 186.3, 30, 55, taken=segs)
    if sp2:
        core = tuple(sp2["core"])
        for a, b in sp2["segments"]:
            if not (a <= core[0] and core[1] <= b + 0.3):
                assert not any(a < y and x < b for x, y in segs)


def test_no_story_without_speech():
    assert story.plan(50, 40, 60, [], np.zeros(100), None, 100, 30, 55) is None


def test_transitions_only_on_time_jumps_and_rotate():
    t = story.transitions([5.0, 9.0, 14.0, 20.0], seed=0, jumps=[30, 1.0, 12, 40])
    assert [x for x, _ in t] == [5.0, 14.0, 20.0]
    assert [k for _, k in t] == ["glitch", "whip", "leak"]
    fx = motion_fx(get_style("story"), [], None, 30, 1080, 1920,
                   transitions=[(5.0, "glitch"), (14.0, "whip"), (20.0, "leak")])
    assert "rgbashift" in fx and "gblur" in fx and "gamma_g" in fx
    assert "vignette" in fx and "fade=t=out" in fx


def test_glow_captions_build_up_with_labels_and_chat():
    st = get_style("story")
    words = [{"w": w, "s": i * 0.3, "e": i * 0.3 + 0.25}
             for i, w in enumerate("Michael Jackson has the biggest selling album".split())]
    ass, _ = captions.build_ass(st, words, 5.0, "", seed=1,
                                labels=[{"text": "chat : buy for rudy", "start": 3, "end": 4}],
                                chat={"start": 3, "end": 4, "msgs": [("bob", "buy for rudi")]})
    events = [ln for ln in ass.splitlines() if ln.startswith("Dialogue")]
    first = [e for e in events if e.startswith("Dialogue: 2,0:00:00.00")][0]
    assert "MICHAEL" in first and r"\alpha&HFF&}JACKSON" in first   # later words hidden
    assert any("*CHAT : " in e and "BUY FOR RUDY*" in e for e in events)
    assert any("bob" in e and "buy for rudi" in e for e in events)
    assert sum(1 for e in events if r"\blur14" in e) >= 5            # glow layer per word


def test_story_renders_several_moments(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=480x270:r=30:d=190",
                    "-f", "lavfi", "-i", "sine=f=300:d=190", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "40", "-shortest", str(src)], check=True)
    words = _words()
    curve = np.zeros(190); curve[120:128] = 1.0
    sp = story.plan(124.0, 115, 135, words, curve, _chat(118), 190, 30, 55)
    style = get_style("story")
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "t"}, {})
    c = Candidate(sp["core"][0], sp["core"][1], 124.0, 1.0, story=sp, hook="test")
    clip = pipeline.render_candidate(job, src, 0.0, c, words, curve, None, 0, style)
    out = pipeline.job_dir(job["id"]) / clip["file"]
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert abs(dur - clip["out_length"]) < 0.3 and abs(clip["out_length"] - sp["length"]) < 0.5
    info = clip["story_info"]
    assert info["moments"] == len(sp["segments"]) and info["chat_card"]
    assert info["label"] == "CHAT : buy for rudi" and info["transitions"]


def test_story_option_reaches_the_style():
    assert pipeline.style_overrides({"story": False}) == {"story": False}
    assert get_style("streamer").story and get_style("streamer").caption.fx == "glow"
    assert not get_style("podcast").story


def test_long_stream_gets_its_story_window_transcribed(tmp_path, monkeypatch):
    """Streams over 25 min are only transcribed around the candidates; a story needs the
    minutes around its peak, so those are transcribed before planning."""
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "WHISPER_MODEL", "small")
    monkeypatch.setattr(pipeline, "WHISPER_FULL_MAX", 60)        # pretend it's a long stream
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=900",
                    "-f", "lavfi", "-i", "sine=f=300:d=900", "-filter_complex",
                    "[1:a]volume='0.05+0.9*between(t,620,626)':eval=frame[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "40", str(src)], check=True)
    every = _words(n=260, t=2.0)
    asked = []

    def fake_transcribe(path, start=0, end=None, language=None, hint=None, **kw):
        asked.append((start, end))
        return [w for w in every if start <= w["s"] < (end or 1e9)]
    monkeypatch.setattr("clipszone.signals.transcript.transcribe", fake_transcribe)
    job = pipeline.run_job(pipeline.new_job({"type": "file", "path": str(src), "name": "s"},
                                            {"style": "story", "n_clips": 1, "judge": "local", "story": True}))
    assert job["status"] == "done", job.get("error")
    assert any("Transcribing the story" in e["msg"] for e in job["log"])
    assert any(b - a > 100 for a, b in asked if b)                 # the whole story window
    assert job["clips"][0]["story_info"]["moments"] >= 2
