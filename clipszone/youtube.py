"""Everything that talks to YouTube, via yt-dlp.

Engagement data we pull (the same signals human clippers look at):
  * heatmap      - YouTube's "Most replayed" graph (strongest single signal)
  * live_chat    - chat replay of past livestreams (chat explodes on funny moments)
  * comments     - timestamps people quote in comments ("4:32 bro 💀")
  * automatic captions (json3) - word-level timings, used when Whisper is off
"""
from __future__ import annotations

import json
import logging
import pathlib
import random
import re
import time
from typing import Any, Callable

import yt_dlp

from . import config

log = logging.getLogger(__name__)

Progress = Callable[[str], None]


class _Quiet:
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


ANSI = re.compile(r"\x1b\[[0-9;]*m|\[0;\d+m|\[0m")


def explain(msg: str) -> str:
    """Make yt-dlp errors readable: strip colour codes and decode ffmpeg exit codes, which
    on Windows are ffmpeg error tags (3436169992 = -858797304 = "HTTP 403 Forbidden")."""
    msg = ANSI.sub("", str(msg))

    def tag(m):
        code = int(m.group(1))
        if code > 2 ** 31:
            code -= 2 ** 32
        if code >= 0:
            return m.group(0)
        raw = (-code).to_bytes(4, "little")
        name = {b"\xf8400": "HTTP 400 Bad Request", b"\xf8401": "HTTP 401 Unauthorized",
                b"\xf8403": "HTTP 403 Forbidden", b"\xf8404": "HTTP 404 Not Found",
                b"\xf84XX": "HTTP 4xx error", b"\xf85XX": "HTTP 5xx error",
                b"INDA": "invalid data", b"EOF ": "end of file"}.get(raw)
        return f"{m.group(0)} ({name})" if name else m.group(0)
    return re.sub(r"ffmpeg exited with code (-?\d+)", tag, msg)


TRANSIENT = re.compile(r"confirm you.?re not a bot|http 403 forbidden|http 5xx|sign in to confirm|http error 429|too many requests|"
                       r"http error 403|http error 5\d\d|timed? ?out|connection (?:reset|aborted|refused)|"
                       r"remote end closed|temporarily unavailable|unable to download (?:video|webpage)",
                       re.I)
BOT_CHECK = re.compile(r"confirm you.?re not a bot", re.I)
# Videos that need a signed-in account: retrying never helps, only cookies do.
LOGIN_ONLY = re.compile(r"confirm your age|age.restricted|inappropriate for some users|"
                        r"members.only|join this channel|private video|this video is private", re.I)
COOKIE_HELP = ("Sign in to YouTube in Firefox and run  $env:CLIPSZONE_COOKIES_FROM_BROWSER=\"firefox\"  "
               "(PowerShell) before ClipsZone. Chrome/Edge on Windows lock their cookies, so use "
               "Firefox, or export a cookies.txt and set CLIPSZONE_COOKIES_FILE to its path.")


class SectionBlocked(RuntimeError):
    """YouTube refused every way of downloading just part of the video."""


class NeedsLogin(RuntimeError):
    """The video needs a signed-in YouTube account (age-restricted, members-only, private)."""


def _retry(what: str, fn: Callable[[], Any]) -> Any:
    """Run a yt-dlp call, retrying transient failures (bot checks, rate limits, network) with
    exponential backoff. Permanent errors (private, removed, no such channel) fail at once."""
    tries = max(1, config.YT_RETRIES)
    for k in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            msg = explain(str(e))
            if LOGIN_ONLY.search(msg):
                kind = ("age-restricted" if re.search(r"age|inappropriate", msg, re.I)
                        else "members-only" if re.search(r"member|join", msg, re.I) else "private")
                cookies = config.COOKIES_FROM_BROWSER or config.COOKIES_FILE
                raise NeedsLogin(
                    f"{what}: this video is {kind} and needs a signed-in YouTube account. "
                    + ("The browser cookies you set did not give access (is that browser signed "
                       "in to an account that can watch it?)." if cookies else COOKIE_HELP)) from e
            if k == tries - 1 or not TRANSIENT.search(msg):
                if BOT_CHECK.search(msg) and not (config.COOKIES_FROM_BROWSER or config.COOKIES_FILE):
                    raise RuntimeError(
                        f"{what}: YouTube asked to confirm you're not a bot (tried {k + 1}x). "
                        + COOKIE_HELP) from e
                if msg != str(e):
                    raise RuntimeError(f"{what}: {msg}") from e
                raise
            wait = config.YT_RETRY_WAIT * (2 ** k) + random.uniform(0, config.YT_RETRY_WAIT)
            log.warning("%s failed (%s) - retry %d/%d in %.0fs", what,
                        msg.strip().splitlines()[0][:160] if msg.strip() else type(e).__name__,
                        k + 2, tries, wait)
            time.sleep(wait)


def _download(what: str, opts: dict, url: str) -> None:
    def go():
        with _ydl(**opts) as ydl:
            ydl.download([url])
    _retry(what, go)


def _ydl(**opts) -> yt_dlp.YoutubeDL:
    base = {"quiet": True, "no_warnings": True, "logger": _Quiet(), "noprogress": True}
    # YouTube sometimes asks to "confirm you're not a bot": reuse a logged-in browser session.
    if config.COOKIES_FROM_BROWSER:
        base["cookiesfrombrowser"] = (config.COOKIES_FROM_BROWSER,)
    elif config.COOKIES_FILE:
        base["cookiefile"] = config.COOKIES_FILE
    base.update(opts)
    return yt_dlp.YoutubeDL(base)


def is_youtube_url(s: str) -> bool:
    return bool(re.search(r"(youtube\.com|youtu\.be)", s or ""))


def normalize_channel_url(url: str) -> str:
    url = url.strip()
    if url.startswith("@"):
        url = "https://www.youtube.com/" + url
    if not url.startswith("http"):
        url = "https://www.youtube.com/@" + url.lstrip("@")
    return re.sub(r"/(videos|streams|shorts|featured|live)/?$", "", url.rstrip("/"))


def list_channel_videos(channel: str, limit: int = 30) -> list[dict[str, Any]]:
    """Recent long-form videos + past livestreams of a channel, ranked by clip potential."""
    base = normalize_channel_url(channel)
    out: dict[str, dict] = {}
    for tab in ("videos", "streams"):
        def go(tab=tab):
            with _ydl(extract_flat="in_playlist", playlistend=limit) as ydl:
                return ydl.extract_info(f"{base}/{tab}", download=False)
        try:
            info = _retry(f"Listing {tab}", go)
        except Exception:
            continue
        for e in (info or {}).get("entries") or []:
            if not e or not e.get("id"):
                continue
            dur = e.get("duration") or 0
            if dur and dur < 90:          # already a short
                continue
            out[e["id"]] = {
                "id": e["id"],
                "title": e.get("title") or "",
                "duration": dur,
                "views": e.get("view_count") or 0,
                "is_stream": tab == "streams",
                "thumbnail": f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg",
                "url": f"https://www.youtube.com/watch?v={e['id']}",
                "channel": (info or {}).get("channel") or (info or {}).get("title") or "",
            }
    vids = list(out.values())
    # Clip potential: views matter most, streams/longer videos contain more moments.
    for v in vids:
        length_bonus = min((v["duration"] or 600) / 3600, 3) + 1
        v["potential"] = (v["views"] or 1) ** 0.5 * length_bonus * (1.3 if v["is_stream"] else 1)
    vids.sort(key=lambda v: v["potential"], reverse=True)
    return vids[:limit]


def fetch_info(url: str, with_comments: bool = True, max_comments: int = 400) -> dict:
    opts: dict[str, Any] = {"skip_download": True}
    if with_comments:
        opts.update(getcomments=True, extractor_args={
            "youtube": {"max_comments": [str(max_comments), "all", "0", "0"],
                        "comment_sort": ["top"]}})
    def go():
        with _ydl(**opts) as ydl:
            return ydl.sanitize_info(ydl.extract_info(url, download=False))
    return _retry("Reading video info", go)


def download_video(url: str, out_dir: pathlib.Path, progress: Progress | None = None,
                   max_height: int | None = None) -> pathlib.Path:
    h = max_height or config.MAX_SOURCE_HEIGHT

    def hook(d):
        if progress and d.get("status") == "downloading":
            pct = (d.get("_percent_str") or "").strip()
            progress(f"Downloading video {pct}")

    opts = {
        "format": f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "progress_hooks": [hook],
    }
    _download("Video download", opts, url)
    files = sorted(out_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    files = [f for f in files if f.suffix not in (".part", ".json", ".ytdl")]
    if not files:
        raise RuntimeError("Download failed")
    return files[0]


def download_audio(url: str, out_dir: pathlib.Path, progress: Progress | None = None) -> pathlib.Path:
    """Audio only (~60 MB per hour) - enough to analyse a long stream before downloading video."""
    def hook(d):
        if progress and d.get("status") == "downloading":
            progress(f"Downloading audio {(d.get('_percent_str') or '').strip()}")

    opts = {"format": "ba[ext=m4a]/ba/b", "outtmpl": str(out_dir / "audio.%(ext)s"),
            "progress_hooks": [hook]}
    _download("Audio download", opts, url)
    files = [f for f in out_dir.glob("audio.*") if f.suffix not in (".part", ".ytdl")]
    if not files:
        raise RuntimeError("Audio download failed")
    return files[0]


def download_section(url: str, out: pathlib.Path, start: float, end: float) -> pathlib.Path:
    """Download only [start, end] seconds of the video (cut exactly at `start`)."""
    from yt_dlp.utils import download_range_func

    h = config.MAX_SOURCE_HEIGHT
    stem = out.with_suffix("")
    opts = {
        "format": f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(stem) + ".%(ext)s",
        "download_ranges": download_range_func(None, [(max(0.0, start), end)]),
        "force_keyframes_at_cuts": True,
    }
    want = end - max(0.0, start)
    best = None
    errors: list[str] = []
    # 1. exact cut, 2. plain cut, 3. one combined (progressive) format: YouTube sometimes
    #    answers ffmpeg's range requests on the separate DASH streams with HTTP 403.
    plans = ((True, None), (False, None), (False, f"b[height<={h}][protocol^=http]/18/b"))
    for attempt, (keyframes, fmt) in enumerate(plans):
        # Cutting at exact frames re-encodes the section; on some streams (HLS/DASH VODs)
        # that leaves a video track shorter than the audio. Check it and retry the plain way.
        for f in out.parent.glob(stem.name + ".*"):
            f.unlink(missing_ok=True)
        opts["force_keyframes_at_cuts"] = keyframes
        if fmt:
            opts["format"] = fmt
        try:
            _download("Section download", opts, url)
        except Exception as e:  # noqa: BLE001
            errors.append(explain(str(e)))
            log.warning("Section download attempt %d failed: %s", attempt + 1, errors[-1][-200:])
            continue
        files = [f for f in out.parent.glob(stem.name + ".*") if f.suffix in (".mp4", ".mkv", ".webm")]
        if not files:
            continue
        from .reframe import video_span
        a, b = video_span(files[0])
        got = b - a
        if got >= want - 1.5:
            return files[0]
        log.warning("Section video is %.1fs, expected %.1fs (attempt %d)", got, want, attempt + 1)
        keep = files[0].with_name(f"{stem.name}.short{files[0].suffix}")
        if best is None or got > best[1]:
            files[0].replace(keep)
            best = (keep, got)
    if best is None:
        raise SectionBlocked("Section download failed: " + (errors[-1] if errors else "no file"))
    return best[0]           # the pipeline trims the clip to the video that exists


def download_live_chat(url: str, out_dir: pathlib.Path) -> pathlib.Path | None:
    opts = {"skip_download": True, "writesubtitles": True, "subtitleslangs": ["live_chat"],
            "outtmpl": str(out_dir / "chat.%(ext)s")}
    try:
        _download("Chat replay", opts, url)
    except Exception:
        return None
    hits = list(out_dir.glob("chat*.live_chat.json"))
    return hits[0] if hits else None


def download_auto_captions(url: str, out_dir: pathlib.Path, lang: str = "en") -> pathlib.Path | None:
    opts = {"skip_download": True, "writeautomaticsub": True, "writesubtitles": True,
            "subtitleslangs": [lang, f"{lang}.*", f"{lang}-orig"], "subtitlesformat": "json3",
            "outtmpl": str(out_dir / "captions.%(ext)s")}
    try:
        _download("Captions", opts, url)
    except Exception:
        return None
    hits = sorted(out_dir.glob("captions*.json3"))
    return hits[0] if hits else None


def parse_json3_words(path: pathlib.Path) -> list[dict]:
    """YouTube json3 auto-captions -> [{'w','s','e'}] with word timings."""
    data = json.loads(path.read_text(encoding="utf-8"))
    words: list[dict] = []
    for ev in data.get("events", []):
        t0 = ev.get("tStartMs")
        segs = ev.get("segs")
        if t0 is None or not segs:
            continue
        dur = ev.get("dDurationMs", 2000)
        for i, sg in enumerate(segs):
            text = (sg.get("utf8") or "").strip()
            if not text or text == "\n":
                continue
            s = (t0 + sg.get("tOffsetMs", 0)) / 1000
            words.append({"w": text, "s": s, "e": s + 0.4})
        if words:
            words[-1]["e"] = max(words[-1]["s"] + 0.2, (t0 + dur) / 1000)
    words.sort(key=lambda w: w["s"])
    for a, b in zip(words, words[1:]):
        a["e"] = max(a["s"] + 0.08, min(a["e"], b["s"]))
    return words


def save_json(obj: Any, path: pathlib.Path) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
