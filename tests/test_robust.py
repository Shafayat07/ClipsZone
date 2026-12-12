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
