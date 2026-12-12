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
