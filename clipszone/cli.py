"""Clip from the command line - no browser needed.

  python -m clipszone.cli https://www.youtube.com/@channel --videos 3 --clips 5
  python -m clipszone.cli https://www.youtube.com/watch?v=XXXX --style streamer
  python -m clipszone.cli my_video.mp4 --style podcast --censor
  python -m clipszone.cli https://www.youtube.com/@channel --profile shafayat

Profiles (profiles/*.json) hold one channel's settings: clip length and hard cap, title
format, watermark, censor, fonts. Flags like --censor or --music still override them.

Finished Shorts (+ .srt subtitles and upload text) are copied into ./clips/<video title>/.
"""
from __future__ import annotations

import argparse
import logging
import pathlib
import re
import shutil
import sys

from . import pipeline, profiles, youtube
from .styles import STYLES


def _is_channel(s: str) -> bool:
    return s.startswith("@") or bool(re.search(r"youtube\.com/(@|channel/|c/|user/)", s))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ClipsZone - make Shorts from a channel, video or file")
    ap.add_argument("source", nargs="?", help="YouTube channel / video URL, @handle, or a local video file")
    ap.add_argument("--resume", metavar="JOB_ID", default=None,
                    help="re-run a failed job, reusing its downloads, analysis and finished clips")
    ap.add_argument("--style", default="auto", choices=["auto", *STYLES])
    ap.add_argument("--profile", default=None, choices=sorted(profiles.load_all()) or None,
                    help="channel profile from profiles/*.json (e.g. shafayat, gtaplay)")
    ap.add_argument("--clips", type=int, default=5, help="Shorts per video")
    ap.add_argument("--videos", type=int, default=3, help="for channels: how many videos to clip")
    ap.add_argument("--judge", default="auto", choices=["auto", "local", "ollama", "claude"])
    ap.add_argument("--language", default=None, help="e.g. en, es, hi, bn (default: auto)")
    ap.add_argument("--jump-cuts", dest="jump_cuts", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--emoji", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--censor", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--voiceover", default=None, choices=["off", "auto", "kokoro", "piper"],
                    help="add an original spoken hook/context/payoff (free local TTS)")
    ap.add_argument("--vo-voice", default=None, help="TTS voice, e.g. am_adam / af_heart (kokoro)")
    ap.add_argument("--fps", type=int, default=None, choices=[30, 60],
                    help="output frame rate (60 is used only when the source is 60 fps)")
    ap.add_argument("--hook-first", dest="hook_first", action=argparse.BooleanOptionalAction,
                    default=None, help="open on the payoff, rewind to the set-up, loop the end")
    ap.add_argument("--story", dest="story", action=argparse.BooleanOptionalAction, default=None,
                    help="build each Short from several moments (set-up, moment, aftermath); "
                         "on by default for streamer clips")
    ap.add_argument("--music", default=None, help="music mood: auto (match each clip), phonk, hype, funny, sad, epic, chill, suspense, "
                         "or 'none'. Empty mood folders use ClipsZone's own generated tracks")
    ap.add_argument("--min-len", type=float, default=None)
    ap.add_argument("--max-len", type=float, default=None)
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("clips"))
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    opts = {"style": a.style, "n_clips": a.clips, "judge": a.judge, "language": a.language,
            "jump_cuts": a.jump_cuts, "emoji": a.emoji, "censor": a.censor,
            "hook_first": a.hook_first, "story": a.story, "voiceover": a.voiceover, "vo_voice": a.vo_voice, "fps": a.fps,
            "music": "" if a.music == "none" else a.music, "min_len": a.min_len,
            "max_len": a.max_len, "profile": a.profile}

    if a.resume:
        job = pipeline.load_job(a.resume)
        if job is None:
            print(f"No job {a.resume} in {pipeline.config.JOBS_DIR}")
            return 1
        print(f"Resuming {a.resume} ({job.get('status')}: {job.get('error') or job.get('message')})")
        return 0 if _report(pipeline.resume_job(job), a) else 1
    if not a.source:
        ap.error("give a source (channel, video URL or file) or --resume JOB_ID")

    sources: list[dict] = []
    path = pathlib.Path(a.source)
    if path.exists():
        sources.append({"type": "file", "path": str(path.resolve()), "name": path.stem})
    elif _is_channel(a.source):
        vids = youtube.list_channel_videos(a.source, max(a.videos * 3, 12))
        if not vids:
            print(f"No long videos or streams found for {a.source}.\n"
                  "Check the handle (open the channel on YouTube and copy its address, e.g. "
                  "https://www.youtube.com/@IShowSpeed). Channels that only post Shorts have "
                  "nothing to clip.")
            return 1
        # Try the best videos first; ones that need a login are skipped for the next one.
        sources = [{"type": "youtube", "url": v["url"], "title": v["title"], "views": v["views"]}
                   for v in vids]
    elif youtube.is_youtube_url(a.source):
        sources.append({"type": "youtube", "url": a.source})
    else:
        print(f"Not a file, channel or YouTube URL: {a.source}")
        return 1

    channel = len(sources) > 1 or bool(sources and sources[0].get("title"))
    want = a.videos if channel else len(sources)
    failed = done = skipped = 0
    for src in sources:
        if done >= want:
            break
        if src.get("title"):
            print(f"\nClipping: {src['title']}  ({src['views']:,} views)")
        src = {k: v for k, v in src.items() if k not in ("title", "views")}
        job = pipeline.run_job(pipeline.new_job(src, dict(opts)))
        if channel and job["status"] != "done" and "needs a signed-in YouTube account" in (job["error"] or ""):
            skipped += 1
            print(f"  Skipped: {job['error'].split(': ', 2)[-1].split('. ')[0]} - trying the next video")
            continue
        if _report(job, a):
            done += 1
        else:
            failed += 1
    if channel and skipped and not done:
        print("\nEvery video tried needs a signed-in account. " + youtube.COOKIE_HELP)
    return 0 if done else 1


def _report(job: dict, a) -> bool:
    for w in job.get("warnings", []):
        print(f"\n!!! WARNING: {w}\n")
    if job["status"] != "done":
        print(f"FAILED: {job['error']}")
        print(f"Fix the problem, then continue where it stopped with:  "
              f"python -m clipszone.cli --resume {job['id']}")
        return False
    title = re.sub(r'[<>:"/\\|?*]+', "", job["video"].get("title") or job["id"])[:60].strip()
    dest = a.out / (title or job["id"])
    dest.mkdir(parents=True, exist_ok=True)
    jd = pipeline.job_dir(job["id"])
    for c in job["clips"]:
        name = re.sub(r'[<>:"/\\|?*]+', "", c["title"])[:60].strip() or f"clip_{c['index']}"
        base = f"{c['index']:02d} - {name}"
        for key, ext in (("file", ".mp4"), ("srt", ".srt"), ("txt", ".txt")):
            if c.get(key) and (jd / c[key]).exists():
                shutil.copy2(jd / c[key], dest / (base + ext))
        m = c.get("music")
        print(f"  [{c['score']:5.1f}] {c['out_length']:5.1f}s  {c['title']}"
              + (f"   [music: {m['name']}]" if m else ""))
    print(f"Saved {len(job['clips'])} Shorts to {dest.resolve()}\n")
    return True


if __name__ == "__main__":
    sys.exit(main())
