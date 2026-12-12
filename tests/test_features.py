import json
import pathlib
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from clipszone import judge, local_llm, pipeline, textkit
from clipszone.emoji import emoji_code, emoji_png, find_emoji, strip_emoji
from clipszone.reframe import classify
from clipszone.scoring import Candidate
from clipszone.signals import audio


def W(text, start=0.0, step=0.4):
    return [{"w": w, "s": start + i * step, "e": start + i * step + 0.3} for i, w in enumerate(text.split())]


def test_auto_style_rules():
    assert judge.auto_style({"title": "Kai stream highlights"}, True, [], 3600, None) == "streamer"
    assert judge.auto_style({"title": "The Diary Podcast Ep 12"}, False, [], 3600, None) == "podcast"
    assert judge.auto_style({"title": "Breaking Bad S01E02 scene"}, False, [], 2400, None) == "movie"
    assert judge.auto_style({"title": "random"}, False, W("hi " * 10), 1200, None) == "edit"
    assert judge.auto_style(None, False, W("talk " * 3000), 1200, 1, "duo") == "podcast"
    assert judge.auto_style(None, False, W("talk " * 1600), 1200, 2, "facecam") == "streamer"


def test_censor_and_profanity():
    assert textkit.censor("fucking") == "f******"
    assert textkit.censor("Shit!") .startswith("S*")
    assert textkit.censor("hello") == "hello"
    assert textkit.is_profane("bitch")


def test_emoji_helpers():
    assert find_emoji("WAIT FOR IT 💀") == ["💀"]
    assert strip_emoji("WAIT FOR IT 💀") == "WAIT FOR IT"
    assert emoji_code("❤️") == "2764"
    assert emoji_png("💀") is not None          # bundled colour emoji


def test_local_judge_and_text():
    words = W("so um and then. bro no way he actually did that haha haha that is insane! "
              "i can't believe it.", start=100)
    c = Candidate(100, 112, 106, 80, {"audio": 0.9, "chat": 0.8})
    curve = np.zeros(200); curve[104:108] = 1
    judge.tighten(c, words, 5)
    assert c.start > 100                           # filler opening removed
    [c] = judge.judge([c], words, curve)
    assert 0 <= c.ai_score <= 100
    judge.write_text(c, words, {"channel": "xQc Clips"}, "Stream title", "https://y/abc")
    assert c.category == "funny"
    assert c.hook and len(c.hook) <= 60
    assert "#shorts" in c.hashtags and "#xqc" in c.hashtags
    assert "https://y/abc" in c.caption


def test_jump_cuts_and_time_mapping():
    words = [{"w": "a", "s": 0.2, "e": 0.5}, {"w": "b", "s": 0.6, "e": 0.9},
             {"w": "c", "s": 3.0, "e": 3.3}, {"w": "d", "s": 3.4, "e": 3.7}]
    keep = pipeline.jump_cut_ranges(words, 5.0, np.ones(50, bool))
    assert len(keep) == 2
    out = sum(b - a for a, b in keep)
    assert out < 3.0
    assert pipeline.map_time(3.0, keep) == pytest.approx(keep[0][1] - keep[0][0] + 3.0 - keep[1][0])
    assert pipeline.map_time(2.0, keep) is None
    # a pause with sound in it (not silent) is kept
    assert len(pipeline.jump_cut_ranges(words, 5.0, np.zeros(50, bool))) == 1


def test_streaming_audio_matches_in_memory(tmp_path):
    f = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=d=130:a=0.02",
                    "-f", "lavfi", "-i", "sine=f=300:d=130", "-filter_complex",
                    "[1:a]volume='between(t,70,73)':eval=frame[b];[0:a][b]amix=inputs=2:normalize=0",
                    "-ar", "16000", "-ac", "1", str(f)], check=True)
    a = audio.analyse_file(f)
    b = audio.audio_features(audio.load_audio(f))
    assert len(a["excite"]) == len(b["excite"]) == 130
    assert np.allclose(a["excite"], b["excite"], atol=1e-3)
    assert 69 <= int(np.argmax(a["excite"])) <= 72


def test_classify_duo():
    frames = [(i, [(300, 300, 120, 120), (900, 300, 110, 110)]) for i in range(10)]
    assert classify(frames)["kind"] == "duo"
    assert classify([(i, [(100, 100, 40, 40)]) for i in range(10)])["kind"] == "single"
    assert classify([(i, []) for i in range(10)])["kind"] == "none"


def test_ollama_judge_with_fake_server(monkeypatch):
    reply = {"clips": [{"id": 1, "virality": 95, "category": "funny", "trim_start": 1,
                        "trim_end": 0, "hook": "He lost it", "title": "He lost it 😂",
                        "hashtags": ["funny", "#shorts"]},
                       {"id": 0, "virality": 20, "category": "other", "trim_start": 0,
                        "trim_end": 0, "hook": "meh", "title": "meh", "hashtags": []}]}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            self.send_response(200); self.end_headers()
            self.wfile.write(json.dumps({"models": [{"name": "qwen2.5:7b"}]}).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body["format"]["type"] == "object"
            self.send_response(200); self.end_headers()
            self.wfile.write(json.dumps({"message": {"content": json.dumps(reply)}}).encode())

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr("clipszone.config.OLLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    assert local_llm.available()
    words = W("bro this is crazy " * 20)
    cands = [Candidate(0, 20, 10, 50), Candidate(20, 40, 30, 50)]
    out = local_llm.rerank(cands, words, "t", "c", "Streamer", 10)
    srv.shutdown()
    assert out[0].hook == "He lost it" and out[0].start == 21
    assert out[0].hashtags == ["#funny", "#shorts"]


@pytest.mark.slow
def test_full_pipeline_podcast_with_everything(tmp_path, monkeypatch):
    """Talking-style video: jump cuts, emoji, censor bleep, auto exports."""
    monkeypatch.setattr("clipszone.config.JOBS_DIR", tmp_path)
    monkeypatch.setattr("clipszone.config.WHISPER_MODEL", "small")
    # tone bursts = "speech", with long silent pauses between sentences
    expr = "+".join(f"between(t,{s},{s + 2.5})" for s in range(5, 115, 4)) + "+between(t,60,64)*2"
    src = tmp_path / "talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=120",
                    "-f", "lavfi", "-i", "sine=f=220:d=120", "-filter_complex",
                    f"[1:a]volume='0.3*({expr})':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
    text = ("so this money thing is fucking insane bro. no way he did that haha. "
            "i can't believe it honestly. ")

    def fake_transcribe(path, start=0, end=None, language=None, hint=None, **kw):
        out, t = [], 5.0
        while t < 115:
            for i, w in enumerate(text.split()[:9]):
                if start <= t + i * 0.27 < (end or 1e9):
                    out.append({"w": w, "s": t + i * 0.27, "e": t + i * 0.27 + 0.22})
            t += 4
        return out

    monkeypatch.setattr("clipszone.signals.transcript.transcribe", fake_transcribe)
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "talk"},
                           {"style": "podcast", "n_clips": 1, "judge": "local", "censor": True})
    job = pipeline.run_job(job)
    assert job["status"] == "done", job["error"]
    c = job["clips"][0]
    assert c["jump_cuts"] > 0 and c["out_length"] < c["length"]
    d = tmp_path / job["id"]
    assert "f******" in (d / c["srt"]).read_text(encoding="utf-8")
    assert "TITLE:" in (d / c["txt"]).read_text(encoding="utf-8")
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "csv=p=0", str(d / c["file"])], capture_output=True,
                               text=True).stdout)
    assert abs(dur - c["out_length"]) < 0.5
    # re-render with a new hook and style keeps working
    new = pipeline.rerender(job, 1, {"hook": "New hook 🔥", "style": "meme"})
    assert new["hook"] == "New hook 🔥" and new["version"] == 2


@pytest.mark.slow
def test_cli_on_local_file(tmp_path, monkeypatch):
    from clipszone import cli
    monkeypatch.setattr("clipszone.config.JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr("clipszone.config.WHISPER_MODEL", "off")
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=80",
                    "-f", "lavfi", "-i", "sine=f=440:d=80", "-filter_complex",
                    "[1:a]volume='0.02+0.9*between(t,40,43)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
    rc = cli.main([str(src), "--clips", "1", "--out", str(tmp_path / "out")])
    assert rc == 0
    files = list((tmp_path / "out").rglob("*.mp4"))
    assert len(files) == 1


@pytest.mark.slow
def test_cli_with_profile_caps_length(tmp_path, monkeypatch):
    from clipszone import cli, pipeline
    monkeypatch.setattr("clipszone.config.JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr("clipszone.config.WHISPER_MODEL", "off")
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=80",
                    "-f", "lavfi", "-i", "sine=f=440:d=80", "-filter_complex",
                    "[1:a]volume='0.02+0.9*between(t,40,43)':eval=frame[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
    assert cli.main([str(src), "--clips", "1", "--profile", "shafayat", "--out", str(tmp_path / "out")]) == 0
    job = pipeline.list_jobs()[0]
    job = pipeline.load_job(job["id"])
    assert job["profile"] == "shafayat" and job["style_used"] == "skslayed"
    assert all(c["out_length"] <= 20.01 for c in job["clips"])
    assert all(c["hook_first"] for c in job["clips"])     # the profile opens on the payoff


def test_clip_is_kept_inside_the_real_video(tmp_path):
    from clipszone import pipeline, render
    from clipszone.reframe import Plan
    from clipszone.scoring import Candidate
    from clipszone.styles import get_style
    # 20 s of audio but only 12 s of video: what a bad section download looks like
    src = tmp_path / "short_video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=12",
                    "-f", "lavfi", "-i", "sine=f=440:d=20", "-c:v", "libx264", "-preset", "ultrafast",
                    str(src)], check=True)
    c = Candidate(start=105, end=115, peak=110, score=1, reasons={})      # offset 100 -> 5..15 s
    pipeline.fit_to_video(c, src, 100.0)
    assert c.end <= 112.0 and abs((c.end - c.start) - 10) < 0.2 and c.start <= c.peak
    # and the renderer holds the last frame instead of going black if asked to run past it
    out = tmp_path / "o.mp4"
    render.render_clip(src, out, 6, 18, Plan("blur_fit", 640, 360), get_style("movie"), None, [], None,
                       music=None)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "11.5", "-i", str(out), "-frames:v", "1",
                          "-vf", "scale=32:32", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True).stdout
    assert raw and sum(raw) / len(raw) > 20          # not black
