"""Robustness: yt-dlp retries, transcript cache, caption-first screening, resume."""
import pytest

from clipszone import config, youtube


def test_retry_recovers_from_bot_check(monkeypatch):
    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("ERROR: [youtube] abc: Sign in to confirm you're not a bot")
        return "ok"
    assert youtube._retry("test", flaky) == "ok" and len(calls) == 3


def test_retry_gives_up_with_cookie_advice(monkeypatch):
    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    monkeypatch.setattr(config, "COOKIES_FROM_BROWSER", "")
    monkeypatch.setattr(config, "COOKIES_FILE", "")
    calls = []

    def bot():
        calls.append(1)
        raise RuntimeError("Sign in to confirm you're not a bot")
    with pytest.raises(RuntimeError, match="CLIPSZONE_COOKIES_FROM_BROWSER"):
        youtube._retry("test", bot)
    assert len(calls) == config.YT_RETRIES


def test_permanent_errors_fail_fast(monkeypatch):
    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    calls = []

    def gone():
        calls.append(1)
        raise RuntimeError("ERROR: [youtube] abc: Video unavailable. This video is private")
    with pytest.raises(RuntimeError, match="private"):
        youtube._retry("test", gone)
    assert len(calls) == 1


def test_transcripts_are_cached_per_video(tmp_path, monkeypatch):
    from clipszone import pipeline
    from clipszone.signals import transcript as tr
    calls = []

    def fake(path, start=0, end=None, language=None, hint=None, **kw):
        calls.append((start, end, kw.get("model")))
        tr.last_language = "en"
        return [{"w": "hi", "s": start + 1, "e": start + 1.2}]
    monkeypatch.setattr(tr, "transcribe", fake)
    media = tmp_path / "a.m4a"
    media.write_bytes(b"x")
    key = pipeline.transcript_key({"video": {"id": "abc123"}}, media)
    assert key == "yt-abc123"
    w1 = pipeline.transcribe_cached(key, media, 10, 40, None, None, config.WHISPER_MODEL)
    w2 = pipeline.transcribe_cached(key, media, 10, 40, None, None, config.WHISPER_MODEL)
    assert w1 == w2 and len(calls) == 1                        # second run: from the cache
    pipeline.transcribe_cached(key, media, 10, 40, None, None, "base")
    assert len(calls) == 2 and calls[-1][2] == "base"           # other model: its own entry
    fkey = pipeline.transcript_key({"video": {}}, media)
    assert fkey.startswith("file-") and fkey == pipeline.transcript_key({"video": {}}, media)


def test_captions_skip_screening_and_finalists_use_main_model(tmp_path, monkeypatch):
    """With YouTube captions, Whisper doesn't run on every candidate; only the rendered
    clips get the main model."""
    import subprocess
    from clipszone import pipeline
    from clipszone.signals import transcript as tr
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "WHISPER_MODEL", "small")
    monkeypatch.setattr(config, "WHISPER_SCREEN_MODEL", "base")
    (tmp_path / "jobs").mkdir()
    calls = []

    def fake(path, start=0, end=None, language=None, hint=None, **kw):
        calls.append((start, end, kw.get("model", "small")))
        tr.last_language = "en"
        return [{"w": f"w{i}", "s": start + 3 + i * 0.4, "e": start + 3.3 + i * 0.4} for i in range(20)]
    monkeypatch.setattr(tr, "transcribe", fake)
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=300",
                    "-f", "lavfi", "-i", "sine=f=300:d=300", "-filter_complex",
                    "[1:a]volume='0.05+0.9*between(t,100,103)+0.9*between(t,220,223)':eval=frame[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "40", str(src)], check=True)
    job = pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                           {"style": "streamer", "n_clips": 1, "judge": "local"})
    job = pipeline.run_job(job)
    assert job["status"] == "done", job.get("error")
    models = [m for _, _, m in calls]
    assert models[0] == "base" and calls[0][1] is None          # 5 min video: screened with base
    assert models.count("small") == 1                           # only the one rendered clip
    n = len(calls)
    job2 = pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                            {"style": "streamer", "n_clips": 1, "judge": "local"})
    assert pipeline.run_job(job2)["status"] == "done"
    assert len(calls) == n                                      # second run: all cached


def test_failed_job_resumes_without_redoing_work(tmp_path, monkeypatch):
    import subprocess
    from clipszone import pipeline
    from clipszone.signals import audio as audio_sig
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "WHISPER_MODEL", "off")
    (tmp_path / "jobs").mkdir()
    src = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=150",
                    "-f", "lavfi", "-i", "sine=f=300:d=150", "-filter_complex",
                    "[1:a]volume='0.05+0.9*between(t,40,43)+0.9*between(t,110,113)':eval=frame[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "40", str(src)], check=True)
    analysed = []
    real_analyse = audio_sig.analyse_file
    monkeypatch.setattr(audio_sig, "analyse_file", lambda p: analysed.append(1) or real_analyse(p))
    real_render = pipeline.render_candidate

    def crash_on_second(job, s, off, c, words, curve, sil, index, style):
        if index == 1:
            raise RuntimeError("disk full")
        return real_render(job, s, off, c, words, curve, sil, index, style)
    monkeypatch.setattr(pipeline, "render_candidate", crash_on_second)
    job = pipeline.run_job(pipeline.new_job({"type": "file", "path": str(src), "name": "v"},
                                            {"style": "streamer", "n_clips": 2, "judge": "local"}))
    assert job["status"] == "error" and len(job["clips"]) == 1
    first = pipeline.job_dir(job["id"]) / job["clips"][0]["file"]
    mtime = first.stat().st_mtime_ns

    monkeypatch.setattr(pipeline, "render_candidate", real_render)
    job = pipeline.resume_job(pipeline.load_job(job["id"]))
    assert job["status"] == "done", job.get("error")
    assert len(job["clips"]) == 2 and job["resumes"] == 1
    assert analysed == [1]                                     # audio analysed once
    assert first.stat().st_mtime_ns == mtime                    # finished clip kept as is
    assert any("Resuming" in e["msg"] for e in job["log"])


def test_age_restricted_fails_at_once_with_login_advice(monkeypatch):
    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    monkeypatch.setattr(config, "COOKIES_FROM_BROWSER", "")
    monkeypatch.setattr(config, "COOKIES_FILE", "")
    calls = []

    def age():
        calls.append(1)
        raise RuntimeError("ERROR: [youtube] x: Sign in to confirm your age. This video may be "
                           "inappropriate for some users.")
    with pytest.raises(youtube.NeedsLogin, match="age-restricted.*firefox"):
        youtube._retry("Reading video info", age)
    assert len(calls) == 1                                     # no pointless retries


def test_channel_mode_skips_login_only_videos(monkeypatch, tmp_path, capsys):
    from clipszone import cli, pipeline
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path)
    vids = [{"url": f"https://youtu.be/v{i}", "title": f"Video {i}", "views": 10 - i} for i in range(4)]
    monkeypatch.setattr(youtube, "list_channel_videos", lambda *a, **k: vids)
    ran = []

    def fake_run(job):
        ran.append(job["source"]["url"])
        if job["source"]["url"].endswith("v0"):
            job.update(status="error", error="NeedsLogin: Reading video info: this video is "
                       "age-restricted and needs a signed-in YouTube account. Sign in...")
        else:
            job.update(status="done", clips=[], video={"title": job["source"]["url"]})
        return job
    monkeypatch.setattr(pipeline, "run_job", fake_run)
    assert cli.main(["https://www.youtube.com/@someone", "--videos", "1", "--out", str(tmp_path / "o")]) == 0
    assert ran == ["https://youtu.be/v0", "https://youtu.be/v1"]
    assert "trying the next video" in capsys.readouterr().out


def test_ffmpeg_exit_codes_are_decoded_and_403_is_retried(monkeypatch):
    # Windows reports ffmpeg's AVERROR as an unsigned exit code; 3436169992 is HTTP 403.
    msg = youtube.explain("\x1b[0;31mERROR:\x1b[0m ffmpeg exited with code 3436169992")
    assert msg == "ERROR: ffmpeg exited with code 3436169992 (HTTP 403 Forbidden)"
    assert "(invalid data)" in youtube.explain("ffmpeg exited with code -1094995529")
    assert youtube.explain("ffmpeg exited with code 1") == "ffmpeg exited with code 1"

    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    calls = []

    def forbidden():
        calls.append(1)
        if len(calls) < 2:
            raise RuntimeError("ERROR: ffmpeg exited with code 3436169992")
        return "ok"
    assert youtube._retry("test", forbidden) == "ok" and len(calls) == 2


def test_section_download_tries_a_combined_format_then_reports_blocked(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "YT_RETRY_WAIT", 0)
    formats = []

    def blocked(what, opts, url):
        formats.append(opts["format"])
        raise RuntimeError("ERROR: ffmpeg exited with code 3436169992")
    monkeypatch.setattr(youtube, "_download", blocked)
    with pytest.raises(youtube.SectionBlocked, match="HTTP 403"):
        youtube.download_section("https://youtu.be/x", tmp_path / "s.mp4", 10, 40)
    assert len(formats) == 3 and "protocol^=http" in formats[-1]


def test_blocked_sections_fall_back_to_one_full_download(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from clipszone import pipeline
    monkeypatch.setattr(config, "JOBS_DIR", tmp_path / "jobs")
    job = pipeline.new_job({"type": "youtube", "url": "https://youtu.be/x", "name": "v"}, {})
    d = pipeline.job_dir(job["id"])
    full = d / "source.mp4"
    sections, downloads, used = [], [], []

    def section(url, out, a, b):
        sections.append(a)
        raise youtube.SectionBlocked("Section download failed: HTTP 403 Forbidden")

    def whole(url, out_dir, progress=None, max_height=None):
        downloads.append(max_height)
        full.write_bytes(b"x")
        return full
    monkeypatch.setattr(youtube, "download_section", section)
    monkeypatch.setattr(youtube, "download_video", whole)
    monkeypatch.setattr(pipeline, "render_candidate",
                        lambda job, src, off, c, *a: used.append((src, off)) or {"index": len(used),
                                                                                "file": "x.mp4"})
    cands = [SimpleNamespace(start=100.0, end=130.0), SimpleNamespace(start=500.0, end=530.0)]
    pipeline._render_all(job, pipeline.Reporter(job), d, job["source"], None, 3600.0, cands, [],
                         None, None, SimpleNamespace(name="streamer"))
    assert sections == [100.0 - pipeline.SECTION_PAD]       # tried once, then gave up on sections
    assert downloads == [720]                               # whole video fetched once, at 720p
    assert used == [(full, 0.0), (full, 0.0)]               # every clip cut from it
    assert job["full_video_fallback"] and any("blocked" in w for w in job["warnings"])
