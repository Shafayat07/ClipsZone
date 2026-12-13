"""The clipping pipeline: source -> signals -> best moments -> judged -> rendered Shorts."""
from __future__ import annotations

import hashlib
import json
import logging
import pathlib
import re
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import replace as dc_replace
from typing import Any

import numpy as np

from . import config, judge, llm, local_llm, profiles, youtube
from . import music as music_lib
from .captions import bleep_ranges, build_ass, build_srt
from .reframe import face_hint, plan as reframe_plan, probe, video_span
from .render import look_for_mood, render_clip, thumbnail
from .scoring import Candidate, fuse, hook_first, pick_clips
from . import beatedit
from . import annotate
from . import fx as fx_lib
from . import humor as humor_lib
from .emoji import emoji_png
from . import story as story_lib
from . import textkit as tk
from . import voiceover as vo_lib
from .signals.music import beat_times
from .signals import audio as audio_sig
from .signals import chat as chat_sig
from .signals import comments as comments_sig
from .signals import heatmap as heatmap_sig
from .signals import transcript as tr
from .signals.scenes import detect_scenes
from .styles import get_style

log = logging.getLogger("clipszone")
_lock = threading.Lock()
WHISPER_FULL_MAX = 25 * 60     # transcribe the whole video only if shorter than this
SMART_DOWNLOAD_MIN = 20 * 60   # longer YouTube videos: audio first, then only the clip sections
SECTION_PAD = 10.0             # extra seconds downloaded around each clip (room for re-trims)


# --------------------------------------------------------------------------- jobs
def job_dir(job_id: str) -> pathlib.Path:
    return config.JOBS_DIR / job_id


def new_job(source: dict, options: dict) -> dict:
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    job = {"id": jid, "created": time.time(), "status": "queued", "progress": 0.0,
           "message": "Queued", "source": source, "options": options, "video": {},
           "signals": [], "clips": [], "log": [], "error": None}
    job_dir(jid).mkdir(parents=True, exist_ok=True)
    save_job(job)
    return job


def save_job(job: dict) -> None:
    with _lock:
        p = job_dir(job["id"]) / "job.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, default=float), encoding="utf-8")
        tmp.replace(p)


def load_job(job_id: str) -> dict | None:
    p = job_dir(job_id) / "job.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def list_jobs() -> list[dict]:
    jobs = []
    for p in config.JOBS_DIR.glob("*/job.json"):
        try:
            jobs.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return sorted(jobs, key=lambda j: j["created"], reverse=True)


def delete_job(job_id: str) -> None:
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


class Reporter:
    def __init__(self, job: dict):
        self.job = job

    def __call__(self, msg: str, progress: float | None = None, level: str = "info") -> None:
        self.job["message"] = msg
        if progress is not None:
            self.job["progress"] = round(progress, 3)
        if level != "debug":
            self.job["log"].append({"t": round(time.time(), 1), "msg": msg, "level": level})
            self.job["log"] = self.job["log"][-80:]
        if level == "warn" and msg not in self.job.setdefault("warnings", []):
            self.job["warnings"].append(msg)
        getattr(log, "warning" if level == "warn" else "info")("[%s] %s", self.job["id"], msg)
        save_job(self.job)


def style_overrides(opts: dict) -> dict:
    o = {k: opts.get(k) for k in ("jump_cuts", "emoji", "censor", "hook_first", "story")
         if opts.get(k) is not None}
    if opts.get("music") is not None:
        o["music_mood"] = opts["music"]
    if opts.get("voiceover") is not None:
        o["voiceover"] = "" if opts["voiceover"] in ("off", "none", False) else opts["voiceover"]
    if opts.get("fps"):
        o["fps"] = int(opts["fps"])
    if opts.get("vo_voice"):
        o["vo_voice"] = opts["vo_voice"]
    return o


# ----------------------------------------------------------------------- pipeline
def run_job(job: dict) -> dict:
    rep = Reporter(job)
    job["status"] = "running"
    try:
        _run(job, rep)
        job["status"] = "done"
        rep(f"Done - {len(job['clips'])} clips ready", 1.0)
    except Exception as e:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = f"{type(e).__name__}: {youtube.explain(str(e))}"
        rep(f"Failed: {e}", level="error")
        log.debug(traceback.format_exc())      # the message above says what went wrong
    save_job(job)
    return job


def _run(job: dict, rep: Reporter) -> None:
    d = job_dir(job["id"])
    opts = job["options"]
    n_clips = int(opts.get("n_clips", 5))
    language = opts.get("language") or None
    src = job["source"]

    info: dict[str, Any] = {}
    words: list[dict] = []
    chat_msgs: list = []
    video: pathlib.Path | None = None

    # 1. Source ---------------------------------------------------------------
    if src["type"] == "youtube":
        url = src["url"]
        info_p = d / "info.json"
        if info_p.exists():
            info = json.loads(info_p.read_text(encoding="utf-8"))
            rep("Resuming: video info from the last run", 0.02)
        else:
            rep("Reading video info, heatmap and comments", 0.02)
            try:
                info = youtube.fetch_info(url, with_comments=True)
            except youtube.NeedsLogin:
                raise
            except Exception as e:  # noqa: BLE001
                rep(f"Comments unavailable ({e}); continuing", level="warn")
                info = youtube.fetch_info(url, with_comments=False)
            youtube.save_json(info, info_p)
        job["video"] = {"title": info.get("title", ""), "channel": info.get("channel", ""),
                        "duration": info.get("duration"), "id": info.get("id"),
                        "views": info.get("view_count"), "was_live": info.get("was_live"),
                        "url": url}
        save_job(job)
        smart = (info.get("duration") or 0) > SMART_DOWNLOAD_MIN
        have = _finished(d, "audio" if smart else "source")
        if have:
            rep(f"Resuming: using the {'audio' if smart else 'video'} downloaded last run", 0.05)
            media = have
            if not smart:
                video = have
        elif smart:
            rep("Long video: downloading audio first (video only for the chosen clips)", 0.05)
            media = youtube.download_audio(url, d, progress=lambda m: rep(m, level="debug"))
        else:
            rep("Downloading video", 0.05)
            video = media = youtube.download_video(url, d, progress=lambda m: rep(m, level="debug"))
        if info.get("was_live") or info.get("live_status") == "was_live":
            rep("Downloading live chat replay", 0.22)
            chat_path = next(iter(d.glob("chat*.live_chat.json")), None) or youtube.download_live_chat(url, d)
            if chat_path:
                chat_msgs = chat_sig.parse_live_chat(chat_path, authors=True)
                rep(f"Chat replay: {len(chat_msgs)} messages")
        cap = next(iter(sorted(d.glob("captions*.json3"))), None) or \
            youtube.download_auto_captions(url, d, lang=(language or "en"))
        if cap:
            words = youtube.parse_json3_words(cap)
            rep(f"YouTube captions: {len(words)} words")
    else:
        video = media = pathlib.Path(src["path"])
        job["video"] = {"title": src.get("name", video.stem), "channel": "", "id": None}

    duration = float(info.get("duration") or 0) or probe(media)["duration"] if video else \
        float(info.get("duration") or 0)
    job["video"]["duration"] = duration
    n = int(duration)

    profile = profiles.get(opts.get("profile"))
    plan_p = d / "plan.json"
    if plan_p.exists() and (d / "curve.npy").exists() and (d / "silence.npy").exists():
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        if plan.get("options") == opts:
            rep("Resuming: moments were already picked; rendering the clips that are missing", 0.7)
            style = get_style(plan["style_key"], style_overrides(opts), profile)
            pick_lengths(style, opts)
            job["style_used"] = plan["style_key"]
            if profile is not None:
                job["profile"] = profile.key
            cands = [Candidate(**{k: v for k, v in c.items() if k != "length"}) for c in plan["cands"]]
            _render_all(job, rep, d, src, video, plan["duration"], cands, plan["words"],
                        np.load(d / "curve.npy"), np.load(d / "silence.npy"), style)
            return

    # 2. Audio ----------------------------------------------------------------
    af_p = d / "audio.npz"
    if af_p.exists():
        af = dict(np.load(af_p))
    else:
        rep("Analysing audio energy (screams, laughter, hype)", 0.28)
        af = audio_sig.analyse_file(media)
        np.savez(af_p, **{k: np.asarray(v) for k, v in af.items()})
    n = max(n, len(af["excite"]))
    np.save(d / "silence.npy", af["silence"])

    # 3. Transcript for the whole video (if short enough / no captions) --------
    whisper_ok = config.WHISPER_MODEL != "off"
    tkey = transcript_key(job, media)
    hq: list[tuple[float, float]] = []          # spans transcribed with the main model
    caption_words = bool(words)
    if not words and whisper_ok and duration <= WHISPER_FULL_MAX:
        # Short videos: the main model straight away. Longer ones: screen with the cheaper
        # model; the clips that get rendered are re-done with the main model (step 7b).
        model = config.WHISPER_MODEL if duration <= 180 else config.WHISPER_SCREEN_MODEL
        rep(f"Transcribing speech (Whisper {model})", 0.33)
        try:
            words = transcribe_cached(tkey, media, 0, None, language, lang_hint(info), model)
            if model == config.WHISPER_MODEL:
                hq.append((0.0, 1e12))
            language = language or tr.lock_language(tr.last_language, lang_hint(info))
            rep(f"Transcript: {len(words)} words")
        except Exception as e:  # noqa: BLE001
            whisper_ok = False
            rep(f"Whisper unavailable ({type(e).__name__}): captions limited", level="warn")

    # 4. Style (auto-detect from what the video is) -----------------------------
    style_key = opts.get("style", "auto")
    if style_key == "auto" and profile is not None and profile.style != "auto":
        style_key = profile.style
    if style_key == "auto":
        hint, cpm = None, None
        if video is not None and duration > 30:
            mid = max(0.0, duration / 2 - 45)
            hint = face_hint(video, mid, min(90, duration))
            cuts = detect_scenes(video, mid, min(mid + 180, duration))
            cpm = len(cuts) / (min(180, duration) / 60)
        style_key = judge.auto_style(info, bool(chat_msgs), words, duration, cpm, hint)
        rep(f"Auto style: {style_key}" + (f" (faces: {hint})" if hint else ""))
    style = get_style(style_key, style_overrides(opts), profile)
    job["style_used"] = style_key
    if profile is not None:
        job["profile"] = profile.key
        rep(f"Profile: {profile.name} (style {style_key}, {style.min_len:g}-{style.max_len:g}s"
            + (f", hard cap {style.hard_cap:g}s" if style.hard_cap else "") + ")")
    no_music = music_lib.missing_warning(style.music_mood)
    if no_music:
        rep(no_music, level="warn")
    min_len, max_len = pick_lengths(style, opts)

    # 5. Fuse signals -----------------------------------------------------------
    rep("Finding the most engaging moments", 0.45)
    sigs = {
        "heatmap": heatmap_sig.heatmap_curve(info, n) if info else None,
        "chat": chat_sig.chat_curve(chat_msgs, n) if chat_msgs else None,
        "comments": comments_sig.comments_curve(info.get("comments") or [], n) if info else None,
        "audio": af["excite"] + 0.25 * audio_sig_flux(af),
        "language": tr.language_curve(words, n) if words else None,
    }
    curve, used = fuse(sigs, n)
    job["signals"] = list(used.keys())
    np.save(d / "curve.npy", curve)
    job["curve"] = [round(float(x), 3) for x in curve[:: max(1, n // 400)]]
    spans = tr.sentences(words) if words else None
    cands = pick_clips(curve, used, max(n_clips * 2, n_clips + 3), min_len, max_len,
                       spans, af.get("silence"))
    if not cands:
        raise RuntimeError("No usable moments found")
    rep(f"Found {len(cands)} candidate moments using: {', '.join(used) or 'nothing'}")

    # 6. Words for candidates with none yet: YouTube captions are enough to judge a moment,
    #    so Whisper (the cheaper screening model) only runs where there are no words.
    for i, c in enumerate(cands):
        have = [x for x in words if c.start - 3 <= x["s"] <= c.end + 3]
        if whisper_ok and not have:
            try:
                rep(f"Transcribing candidate {i + 1}/{len(cands)}", 0.5 + 0.15 * i / len(cands), "debug")
                a, b = max(0, c.start - 3), min(duration, c.end + 3)
                fresh = transcribe_cached(tkey, media, a, b, language, lang_hint(info),
                                          config.WHISPER_SCREEN_MODEL)
                language = language or tr.lock_language(tr.last_language, lang_hint(info))   # keep one language for the video
                words = _splice(words, fresh, a, b)
                if config.WHISPER_SCREEN_MODEL == config.WHISPER_MODEL:
                    hq.append((a, b))
            except Exception as e:  # noqa: BLE001
                whisper_ok = False
                rep(f"Whisper unavailable ({type(e).__name__}); using YouTube captions", level="warn")

    # 7. Judge: free local rules, then optional local AI (Ollama) or paid Claude ----
    rep("Judging which moments will go viral", 0.66)
    for c in cands:
        judge.tighten(c, words, min_len)
    cands = judge.judge(cands, words, curve, af.get("silence"))
    mode = opts.get("judge") or config.JUDGE
    used_judge = "local"
    if mode in ("auto", "ollama") and words and local_llm.available():
        rep(f"Local AI ({config.OLLAMA_MODEL}) is reviewing the moments", 0.68)
        cands = local_llm.rerank(cands, words, job["video"].get("title", ""),
                                 job["video"].get("channel", ""), style.name, min_len)
        used_judge = "ollama"
    elif mode == "claude" and words and llm.available():
        rep("Claude is reviewing the moments", 0.68)
        cands = llm.rerank(cands, words, job["video"].get("title", ""),
                           job["video"].get("channel", ""), style.name, min_len)
        used_judge = "claude"
    job["judge"] = used_judge
    cands = cands[:n_clips]
    for c in cands:
        if not style.beat_edit and not style.story:
            enforce_cap(c, style.hard_cap)

    # 7a. Story edits: build each Short from the moments around its peak (set-up, the
    #     moment, the aftermath). Moments already used by an earlier story are not reused.
    if style.story:
        # Long streams are only transcribed around the candidate moments: a story needs
        # the minutes around its peak, so transcribe those first (cheap model, cached).
        for i, c in enumerate(cands):
            win = story_lib.needs_words(words, c.peak, duration) if whisper_ok else None
            if not win:
                continue
            try:
                rep(f"Transcribing the story around clip {i + 1}/{len(cands)} "
                    f"({(win[1] - win[0]) / 60:.1f} min)", 0.69)
                fresh = transcribe_cached(tkey, media, win[0], win[1], language,
                                          lang_hint(info), config.WHISPER_SCREEN_MODEL)
                language = language or tr.lock_language(tr.last_language, lang_hint(info))
                words = _splice(words, fresh, win[0], win[1])
                hq[:] = [(x, y) for x, y in hq if y <= win[0] or x >= win[1]]
            except Exception as e:  # noqa: BLE001
                whisper_ok = False
                rep(f"Whisper unavailable ({type(e).__name__}): story edits need speech", level="warn")
        taken: list = []
        for i, c in enumerate(cands):
            if not speech_ok(words, c.peak - 30, c.peak + 30):
                rep(f"Clip {i + 1}: the speech here isn't clear (another language or crowd "
                    "noise), so no story edit: a clip focused on the moment instead", level="warn")
                continue
            sp = story_lib.plan(c.peak, c.start, c.end, words, curve, chat_msgs, duration,
                                min_len, max_len, taken) if words else None
            if sp:
                c.story = sp
                c.start, c.end = sp["core"]
                taken += sp["segments"]
                rep(f"Clip {i + 1}: story of {len(sp['segments'])} moments, {sp['length']:.0f} s"
                    + (f", chat card '{sp['chat']['label']}'" if sp.get("chat") else ""))
            else:
                rep(f"Clip {i + 1}: not enough speech around this moment for a story edit - "
                    "made a normal clip instead", level="warn")
        n_story = sum(1 for c in cands if c.story)
        rep(f"Story edits: {n_story}/{len(cands)} clips built from several moments")

    # 7a2. The hook point: for a plain clip, the moment chat exploded is the event. Centre
    #      the clip on it (set-up, the event, the reaction) instead of 30 s of build-up
    #      with the moment at the very end.
    if chat_msgs and not style.beat_edit:
        focused: list[float] = []
        for i, c in enumerate(cands):
            if c.story:
                continue
            old = c.peak
            if focus_on_event(c, chat_msgs, curve, duration, min_len, max_len, focused):
                focused.append(c.peak)
                if abs(c.peak - old) > 2:
                    rep(f"Clip {i + 1}: centred on the moment chat exploded "
                        f"({fmt_time(c.peak)})" + (f": {c.chat['label']}" if c.chat.get("label") else ""))

    # 7b. Accurate captions for the clips that will be rendered: the main Whisper model on
    #     just those windows (cached), replacing caption / screening-model words there.
    if whisper_ok and (style.captions or style.censor) and not style.mute_source:
        wins = [(i, max(0, a - 1), min(duration, b + 1)) for i, c in enumerate(cands)
                for a, b in (c.story["segments"] if c.story else [(c.start - 2, c.end + 2)])]
        for i, a, b in wins:
            if any(x <= a and b <= y for x, y in hq):
                continue
            try:
                rep(f"Transcribing clip {i + 1}/{len(cands)} for captions", 0.68, "debug")
                fresh = transcribe_cached(tkey, media, a, b, language, lang_hint(info),
                                          config.WHISPER_MODEL)
                language = language or tr.lock_language(tr.last_language, lang_hint(info))
                words = _splice(words, fresh, a, b)
                hq.append((a, b))
            except Exception as e:  # noqa: BLE001
                rep(f"Whisper unavailable ({type(e).__name__}); captions from "
                    + ("YouTube captions" if caption_words else "the screening pass"), level="warn")
                break
    used_hooks: set[str] = set()
    for c in cands:
        lo_, hi_ = span_of(c)
        judge.write_text(c, words if speech_ok(words, lo_, hi_) else [], info, job["video"].get("title", ""), job["video"].get("url", ""),
                         used_hooks, style)
    # Viewers' own words about each moment: timestamped comments become stickers, and the
    # best short one replaces the template hook. Plain clips get the chat card too.
    comments = (info or {}).get("comments") or []
    for i, c in enumerate(cands):
        lo, hi = span_of(c)
        if style.quotes and comments:
            c.quotes = fx_lib.quotes(comments, lo, hi) or None
            h = fx_lib.hook_from_quotes(c.quotes or [])
            if h and h.lower() not in used_hooks:
                c.hook = h
                c.hook_src = "comment"
                used_hooks.add(h.lower())
                rep(f"Clip {i + 1}: hook from a viewer comment: \"{h}\"")
        if chat_msgs and not c.story and not c.chat and (style.story or style.impact):
            card = story_lib.chat_card(chat_msgs, c.start, c.end, c.peak)
            if card and c.start - 1 <= card["cause"] <= c.end - 2:
                c.chat = card

    # Checkpoint: a failed render (or a crash) resumes from here, without re-analysing.
    pad = SECTION_PAD + 3
    keep_words = [w for w in words if any(a - pad <= w["s"] <= b + pad for c in cands
                                          for a, b in [span_of(c)])]
    tmp = plan_p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"options": opts, "style_key": style_key, "duration": duration,
                               "cands": [c.to_dict() for c in cands], "words": keep_words},
                              ensure_ascii=False, default=float), encoding="utf-8")
    tmp.replace(plan_p)

    # 8. Render ----------------------------------------------------------------
    _render_all(job, rep, d, src, video, duration, cands, words, curve, af["silence"], style)


def _finished(d: pathlib.Path, stem: str) -> pathlib.Path | None:
    """A complete earlier download (source.* / audio.*) in the job folder, if any."""
    files = [f for f in d.glob(stem + ".*")
             if f.suffix not in (".part", ".ytdl", ".json", ".tmp") and ".part" not in f.name
             and f.stat().st_size > 0]
    return max(files, key=lambda f: f.stat().st_size) if files else None


def pick_lengths(style, opts: dict) -> tuple[float, float]:
    """Clip length range to look for. Beat edits get their output length from the beat plan,
    so they pick a longer stretch of the scene (src_min..src_max) to cut it from."""
    min_len = float(opts.get("min_len") or style.min_len)
    max_len = float(opts.get("max_len") or style.max_len)
    if style.hard_cap:
        max_len = min(max_len, style.hard_cap)
        min_len = min(min_len, max_len)
    if style.beat_edit:
        style.min_len, style.max_len = min_len, max_len
        return style.src_min, style.src_max
    return min_len, max_len


def _render_all(job: dict, rep: "Reporter", d: pathlib.Path, src: dict, video, duration: float,
                cands: list, words: list[dict], curve, silence, style) -> None:
    """Render every candidate. Clips already rendered by an earlier (failed) run of this job
    are kept as they are, so a resumed job only renders what is missing."""
    done = {c["index"]: c for c in job.get("clips", []) if (d / c["file"]).exists()}
    if video is None and job.get("full_video_fallback"):
        video = _finished(d, "source")
    job["clips"] = []
    for i, c in enumerate(cands):
        if i + 1 in done:
            job["clips"].append(done[i + 1])
            continue
        rep(f"Rendering clip {i + 1}/{len(cands)} ({style.name})", 0.72 + 0.27 * i / len(cands))
        if video is not None:
            clip_src, offset = video, 0.0
        else:
            lo, hi = span_of(c)
            a, b = max(0.0, lo - SECTION_PAD), min(duration, hi + SECTION_PAD)
            sec = d / f"section_{i + 1:02d}.mp4"
            prev = sec if sec.exists() else d / f"section_{i + 1:02d}.short.mp4"
            if prev.exists() and prev.stat().st_size > 0 and job.get("resumes"):
                clip_src = prev
            else:
                rep(f"Downloading clip {i + 1} video section", level="debug")
                try:
                    clip_src = youtube.download_section(src["url"], sec, a, b)
                except youtube.SectionBlocked as e:
                    # YouTube blocks partial downloads of this video (HTTP 403 on ffmpeg's
                    # range requests). A normal download still works: get it once, at 720p
                    # to save disk, and cut every remaining clip from it locally.
                    rep(f"YouTube blocked downloading parts of this video ({e}). Downloading the "
                        "whole video once at 720p instead - this takes longer and uses more disk.",
                        level="warn")
                    video = youtube.download_video(src["url"], d, max_height=720,
                                                   progress=lambda m: rep(m, level="debug"))
                    job["full_video_fallback"] = True
                    save_job(job)
                    clip_src, a = video, 0.0
            offset = a
        lo, hi = span_of(c)
        win = [w for w in words if lo - SECTION_PAD <= w["s"] <= hi + SECTION_PAD]
        clip = render_candidate(job, clip_src, offset, c, win, curve, silence, i, style)
        job["clips"].append(clip)
        save_job(job)


def speech_ok(words: list[dict], a: float, b: float) -> bool:
    """True when the transcript of [a, b] is real speech (see transcript.reliable). Speech in
    a language Whisper wasn't set to, or crowd noise, comes out as fragments: those must not
    become captions, quotes or the clip's mood."""
    return tr.reliable([w for w in words if a <= w["s"] < b])


def fmt_time(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def focus_on_event(c: Candidate, chat_msgs: list, curve: np.ndarray, duration: float,
                   min_len: float, max_len: float, taken: list[float]) -> bool:
    """Re-centre a clip on the event chat reacted to: its peak becomes the loudest second
    just before chat exploded, with ~10 s of set-up before and the reaction after."""
    card = story_lib.chat_card(chat_msgs, max(0.0, c.start - 15), c.end + 10, c.peak)
    if not card:
        return False
    cause = card["cause"]
    a, b = int(max(0, cause - 3)), int(min(len(curve), cause + 3))
    p = float(a + int(np.argmax(curve[a:b]))) if b > a else float(cause)
    if any(abs(p - q) < 8 for q in taken):
        return False
    setup = 10.0 if max_len >= 20 else max(5.0, max_len * 0.55)
    after = min(max(7.0, min_len - setup), max_len - setup)
    c.start = round(max(0.0, p - setup), 2)
    c.end = round(min(duration, p + after), 2) if duration else round(p + after, 2)
    c.peak = round(p, 2)
    c.chat = card
    return True


def span_of(c: Candidate) -> tuple[float, float]:
    """Source range a clip needs: its story's whole span, or the clip itself."""
    st = getattr(c, "story", None)
    if st and st.get("segments"):
        return st["segments"][0][0], st["segments"][-1][1]
    return c.start, c.end


def resume_job(job: dict) -> dict:
    """Run a failed or interrupted job again, reusing everything it already finished:
    video info, downloads, audio analysis, transcripts (cache), the picked moments and the
    clips that were rendered."""
    if job.get("status") == "done":
        return job
    job["resumes"] = job.get("resumes", 0) + 1
    job["error"] = None
    job["status"] = "queued"
    save_job(job)
    return run_job(job)


def _splice(words: list[dict], fresh: list[dict], a: float, b: float) -> list[dict]:
    out = [w for w in words if not (a <= w["s"] <= b)] + fresh
    out.sort(key=lambda w: w["s"])
    return out


def transcript_key(job: dict, media: pathlib.Path) -> str:
    """Cache key for a source: the YouTube id, or a fingerprint of the file."""
    vid = (job.get("video") or {}).get("id")
    if vid:
        return f"yt-{vid}"
    try:
        st = media.stat()
        fp = f"{media.name}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        fp = str(media)
    return "file-" + hashlib.md5(fp.encode()).hexdigest()[:16]


def lang_hint(info: dict) -> str | None:
    """The video's language for Whisper: its metadata, else English for a Latin-script title
    (an English streamer abroad must not be transcribed as the crowd's language)."""
    if info.get("language"):
        return info["language"]
    title = info.get("title") or ""
    return "en" if title and tr._latin_share(title) > 0.8 else None


def transcribe_cached(key: str, media: pathlib.Path, start: float, end: float | None,
                      language: str | None, hint: str | None, model: str) -> list[dict]:
    """tr.transcribe with a per-video cache in config.CACHE_DIR/transcripts, so re-running
    or resuming a job (or clipping the same video again) never transcribes twice."""
    path = config.CACHE_DIR / "transcripts" / (re.sub(r"[^\w.-]", "_", key) + ".json")
    entry = f"v3|{model}|{start:.2f}|{'' if end is None else f'{end:.2f}'}|{language or ''}"
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if entry in data:
        tr.last_language = data[entry].get("language") or tr.last_language
        return data[entry]["words"]
    kw = {"hint": hint}
    if model != config.WHISPER_MODEL:
        kw["model"] = model
    words = tr.transcribe(media, start, end, language, **kw)
    data[entry] = {"words": words, "language": tr.last_language}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return words


def enforce_cap(c: Candidate, cap: float) -> None:
    """Hard length cap (e.g. 20 s for Shorts edits). Judges and sentence-snapping can grow a
    clip, so this runs last. Keeps the peak inside, with up to 60% of the clip before it."""
    if not cap or c.end - c.start <= cap:
        return
    start = max(c.start, min(c.peak - cap * 0.6, c.end - cap))
    c.start, c.end = round(start, 2), round(start + cap, 2)


def audio_sig_flux(af: dict) -> np.ndarray:
    f = af["flux"]
    if f.size == 0:
        return f
    med = np.median(f) + 1e-6
    return np.clip(f / med - 1.5, 0, 4)


# ------------------------------------------------------------------- rendering
def quiet_frames(src: pathlib.Path, start: float, dur: float) -> np.ndarray:
    """Per-100 ms 'is quiet' mask for a clip (relative to its own loudness)."""
    x = audio_sig.load_audio(src, start, dur)
    hop = audio_sig.SR // 10
    n = len(x) // hop
    if n == 0:
        return np.zeros(0, bool)
    db = 20 * np.log10(np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1)) + 1e-6)
    loud = np.percentile(db, 90)
    return (db < loud - 18) | (db < -50)


def jump_cut_ranges(rel_words: list[dict], dur: float, quiet: np.ndarray | None,
                    min_gap: float = 0.6) -> list[tuple[float, float]]:
    """Ranges to keep (clip-relative) after removing silent pauses between words.
    `quiet` is a 10-per-second mask; pauses that are not quiet (laughs, action) are kept."""
    if len(rel_words) < 4:
        return [(0.0, dur)]
    keep, cur = [], max(0.0, rel_words[0]["s"] - 0.25)
    for a, b in zip(rel_words, rel_words[1:]):
        gap_a, gap_b = a["e"] + 0.15, b["s"] - 0.12
        if gap_b - gap_a < min_gap:
            continue
        if quiet is not None and quiet.size:
            seg = quiet[int(gap_a * 10):int(np.ceil(gap_b * 10))]
            if seg.size and seg.mean() < 0.85:
                continue                 # something audible happens in the pause - keep it
        keep.append((cur, gap_a))
        cur = gap_b
    keep.append((cur, min(dur, rel_words[-1]["e"] + 0.6)))
    keep = [(a, b) for a, b in keep if b - a > 0.1]
    return keep[:60] if keep else [(0.0, dur)]


def map_time(t: float, keep: list[tuple], skip_first: bool = False) -> float | None:
    """Clip-relative source time -> output time after jump cuts / freezes / slow motion
    (None if cut out). The first time the moment plays counts, not a replay.
    skip_first: ignore the opening range (a flash-forward of a moment that plays again)."""
    acc = 0.0
    for i, k in enumerate(keep):
        a, b = k[0], k[1]
        sp = k[2] if len(k) > 2 else 1.0
        if sp and a <= t <= b and not (skip_first and i == 0):
            return acc + (t - a) / sp
        acc += (b - a) / sp if sp else (b - a)
    return None


def edit_layer(c: Candidate, keep: list[tuple], style, out_cap: float, skip_first: bool,
               rel0: float) -> tuple[list[tuple], dict]:
    """The funny/hype layer on top of a cut (see fx.py): freeze + replay on the peak,
    REPLAY badge, rewind / pop sounds, viewer comment stickers, chat card.
    `rel0` is the source time of clip-relative 0. Returns the new keep and render extras."""
    extra: dict = {"holds": [], "sfx": [], "tags": [], "quotes": [], "chat": None, "labels": [],
                   "impact": None}
    if style.impact:
        keep2, info = fx_lib.add_impact(keep, c.peak - rel0, replay=style.replay,
                                        skip_first=skip_first)
        if info:
            keep = keep2
            imp = info["impact"]
            extra["impact"] = imp
            extra["holds"].append((imp - 0.05, imp + fx_lib.FREEZE + 0.05, 0.22))
            if "replay" in info:
                r0, r1 = info["replay"]
                extra["holds"].append((r0, r1, 0.14))
                extra["tags"].append({"text": "Replay", "start": r0, "end": r1})
                extra["sfx"].append((max(0.0, r0 - 0.15), "rewind"))
    out_dur = sum((k[1] - k[0]) / (k[2] if len(k) > 2 and k[2] else 1.0) for k in keep)
    if out_cap and out_dur > out_cap:
        keep = fx_lib.trim_to(keep, out_cap)
        out_dur = out_cap
    # the big moment and its replay stay clear: cards and stickers go around them
    busy: list[tuple[float, float]] = [(h[0] - 0.6, h[1] + 0.8) for h in extra["holds"]]
    card = c.chat or (c.story or {}).get("chat")
    if card:
        at = map_time(card["cause"] - rel0, keep, skip_first)
        if at is not None:
            at = min(max(0.5, at), max(0.5, out_dur - 2.5))
            for a, b in sorted(busy):
                if at < b and a < at + 2.2:
                    at = b
            if at > out_dur - 2.3:
                at = None
        if at is not None:
            end = at + 2.2
            extra["chat"] = {"start": at, "end": end, "msgs": [tuple(m) for m in card["msgs"]]}
            if card.get("label"):
                extra["labels"].append({"text": card["label"], "start": at + 0.25, "end": end,
                                        "y": 0.62})
            if style.censor:
                extra["chat"]["msgs"] = [(a, " ".join(tk.censor(x) for x in m.split()))
                                         for a, m in extra["chat"]["msgs"]]
            busy.append((at, end))
    for q in c.quotes or []:
        at = map_time(max(q["t"], rel0) - rel0, keep, skip_first)
        if at is None:
            continue
        at = min(max(0.8, at + 0.5), max(0.8, out_dur - 3.2))
        if any(at < b + 0.2 and a < at + 3.0 for a, b in busy):
            alt = max((b for a, b in busy), default=at) + 0.3
            if alt > out_dur - 3.0:
                continue
            at = alt
        extra["quotes"].append({**q, "start": at, "end": at + 3.0})
        extra["sfx"].append((at, "pop"))
        busy.append((at, at + 3.0))
    return keep, extra


def humor_layer(job: dict, c: Candidate, style, extra: dict, keep: list[tuple], rel0: float,
                words: list[dict], out_dur: float, index: int) -> dict:
    """Comedy timing for one clip (humor.py): what kind of moment it is, from the words
    around the peak, the chat that followed and viewers' comments, and the SFX, music cues
    and reaction emoji that sell it. Adds the SFX to extra["sfx"]."""
    empty = {"sfx": [], "cues": [], "emoji": None, "replace_boom": False, "kind": ""}
    if not style.humor:
        return empty
    text = " ".join(w["w"] for w in words if c.peak - 6 <= w["s"] <= c.peak + 4)
    card = c.chat or (c.story or {}).get("chat") or {}
    chat = [m[-1] for m in card.get("msgs", [])]
    quotes = [q["text"] for q in (c.quotes or [])]
    kind = humor_lib.classify(" ".join([text, c.hook or ""]), chat, quotes)
    variant = clip_variant(job, index)
    impact = extra.get("impact")
    if impact is None:
        impact = map_time(c.peak - rel0, keep)
    holds_end = max((h[1] for h in extra.get("holds", [])), default=impact or 0)
    hp = humor_lib.plan(kind, impact, out_dur, hold=max(0.0, holds_end - (impact or 0)),
                        variant=variant)
    seed = music_seed(job)
    for q in hp["cues"]:
        t = music_lib.select(q["mood"], seed, index)
        q["path"] = t.path if t else None
        q["track"] = t.to_dict() if t else None
    hp["cues"] = [q for q in hp["cues"] if q["path"]]
    extra["sfx"] = extra.get("sfx", []) + hp["sfx"]
    if kind:
        log.info("Clip %d: %s moment -> %s", index + 1, kind,
                 ", ".join([n for _, n in hp["sfx"]] + [q["mood"] + " music" for q in hp["cues"]]))
    return hp


def clip_variant(job: dict, index: int) -> int:
    """Which edit variation a clip gets: differs between the clips of a batch, and the
    batch of another video starts somewhere else."""
    return index + int(hashlib.md5(music_seed(job).encode()).hexdigest(), 16) % 3


def vary_style(style, job: dict, index: int):
    """An editor doesn't make every Short the same: rotate the caption look (neon build-up,
    word box, big 2-word pop) and its colours, and whether the replay plays."""
    if not style.vary:
        return style
    v = clip_variant(job, index)
    look = humor_lib.CAPTION_LOOKS[v % len(humor_lib.CAPTION_LOOKS)]
    pal = list(style.caption.palette) or ["FFE600"]
    cap = dc_replace(style.caption)
    if look == "glow":
        cap = dc_replace(cap, fx="glow", highlight_box=False)
    elif look == "box":
        cap = dc_replace(cap, fx="", highlight_box=True, highlight=pal[(v + 1) % len(pal)],
                         words_per_chunk=3, pop=True)
    else:
        cap = dc_replace(cap, fx="", highlight_box=False, highlight=pal[v % len(pal)],
                         words_per_chunk=2, size=int(cap.size * 1.15), pop=True)
    return dc_replace(style, caption=cap, replay=style.replay and v % 3 != 2)


def kind_hook(job: dict, c: Candidate, kind: str, index: int) -> None:
    """Replace a generic template hook ("THE ENDING THOUGH") with one that says what kind of
    moment is coming ("Speed took the biggest L"). Hooks from viewers' comments, quotes and
    a judge stay."""
    if not kind or c.hook_src != "template":
        return
    name = judge.creator_name({"channel": (job.get("video") or {}).get("channel", "")})
    used = {(cl.get("hook") or "").lower() for cl in job.get("clips", [])}
    h = humor_lib.hook_for(kind, name, clip_variant(job, index), used)
    if h:
        c.hook, c.hook_src = h, "moment"


def moment_labels(c: Candidate, extra: dict, keep: list[tuple], teaser_len: float,
                  out_dur: float, flash: bool, context: str = "") -> list[dict]:
    """Labels that tell the viewer what's going on: "10 SECONDS EARLIER" after the cold
    open, what the stream is ("SPEED : IRL STREAM IN CHINA"), "WAIT FOR IT" in the
    seconds before the moment."""
    out: list[dict] = []
    busy = [(lb["start"], lb["end"]) for lb in extra.get("labels", [])]
    if extra.get("chat"):
        busy.append((extra["chat"]["start"], extra["chat"]["end"]))

    def free(a: float, b: float) -> bool:
        return all(b <= x or a >= y for x, y in busy)
    if c.teaser and teaser_len and out_dur > teaser_len + 4:
        back = max(1, int(round(c.teaser[0] - c.start)))
        a, b = teaser_len + 0.05, teaser_len + 1.7
        if free(a, b):
            out.append({"text": f"{back} seconds earlier...", "start": a, "end": b, "y": 0.3})
            busy.append((a, b))
    imp = extra.get("impact")
    if context:
        a = teaser_len + 1.8 if c.teaser else 0.3
        b = min(a + 2.4, (imp - 2.4) if imp is not None else a + 2.4)
        if b - a >= 1.5 and free(a, b):
            out.append({"text": context, "start": round(a, 3), "end": round(b, 3), "y": 0.3})
            busy.append((a, b))
    if imp is not None:
        a, b = imp - 2.3, imp - 0.15
        lo = teaser_len + 1.8 if c.teaser else 1.2
        if a >= lo and free(a, b):
            out.append({"text": "Wait for it", "start": round(a, 3), "end": round(b, 3), "y": 0.3})
    return out


def stream_context(job: dict) -> str:
    """'SPEED : IRL STREAM IN CHINA' - who and what, for viewers who land mid-scroll."""
    v = job.get("video") or {}
    topic = judge.short_topic(v.get("title", ""))
    if not topic:
        return ""
    name = judge.creator_name({"channel": v.get("channel", "")})
    return f"{name} : {topic}" if name and name.lower() not in topic.lower() else topic


def action_marks(src: pathlib.Path, c: Candidate, rplan, extra: dict, keep: list[tuple],
                 offset: float) -> list[dict]:
    """Red circle + arrow on the action, on the frozen frame of the moment."""
    imp = extra.get("impact")
    if imp is None or rplan.layout not in ("crop", "blur_fit"):
        return []
    pt = annotate.motion_point(src, c.peak - offset, src_w=rplan.src_w, src_h=rplan.src_h)
    pos = annotate.to_output(rplan, pt[0], pt[1], c.peak - c.start) if pt else None
    if not pos:
        return []
    return [annotate.mark_overlay(pos, max(0.0, imp - 0.05), imp + fx_lib.FREEZE + 0.4)]


def reaction_overlay(hp: dict, impact: float | None, out_dur: float,
                     beside: bool = False) -> list[dict]:
    """A big reaction emoji (💀 😭 🔥 😳) that pops on the moment, off to the side so it
    doesn't hide the streamer's face (or the circled action when `beside`)."""
    png = emoji_png(hp.get("emoji") or "") if hp.get("emoji") else None
    if not png or impact is None or impact > out_dur - 1.0:
        return []
    size = 230 if beside else 260
    x = int(config.OUT_W * 0.8) - size // 2
    return [{"png": str(png), "start": round(impact + 0.05, 3), "end": round(min(impact + 1.4, out_dur), 3),
             "x": x, "y": int(config.OUT_H * 0.27), "size": size}]


def cue_tracks(hp: dict) -> list[dict]:
    return [{"mood": q["mood"], "at": q["at"], "dur": q["dur"], **(q["track"] or {})}
            for q in hp.get("cues", [])]


def render_candidate(job: dict, src: pathlib.Path, offset: float, c: Candidate,
                     words: list[dict], curve: np.ndarray, silence: np.ndarray | None,
                     index: int, style) -> dict:
    d = job_dir(job["id"])
    if c.story and style.story:
        clip = render_story(job, src, offset, c, words, curve, index, style)
        if clip:
            return clip
    fit_to_video(c, src, offset)
    if style.beat_edit:
        return render_beat_edit(job, src, offset, c, index, style)
    if style.hook_first and not c.teaser:
        cap = min(style.max_len, style.hard_cap or style.max_len)
        vs, ve = video_span(src)
        hook_first(c, words, min(style.min_len, cap), cap, lo=vs + offset,
                   flash=style.hook_mode == "flash")
        c.end = min(c.end, ve + offset - 0.05)
    dur = c.end - c.start
    ls, le = c.start - offset, c.end - offset            # times inside `src`
    scenes = detect_scenes(src, ls, le)
    if not c.teaser:                                     # no flash of the shot before/after
        head, tail = flash_frame_trim([t - ls for t in scenes], words, c, style.min_len)
        if head or tail:
            c.start, c.end = c.start + head, c.end - tail
            dur = c.end - c.start
            ls, le = c.start - offset, c.end - offset
            scenes = [t for t in scenes if ls < t < le]
    rplan = reframe_plan(src, ls, dur, style.layout, scenes,
                         facecam_rect=tuple(style.facecam_rect) or None,
                         facecam_required=style.facecam_required)
    if rplan.note.startswith("FACECAM NOT FOUND"):
        warns = job.setdefault("warnings", [])
        if rplan.note not in warns:
            warns.append(rplan.note)
    rel = [{"w": w["w"], "s": w["s"] - c.start, "e": w["e"] - c.start}
           for w in words if c.start <= w["s"] < c.end - 0.05]
    unclear = bool(rel) and not tr.reliable(rel, min_words=1)
    trusted = not unclear
    if unclear:
        # Whisper turned speech it couldn't understand into fragments: no captions from it
        log.info("Clip %d: speech unclear (%s), captions off", index + 1, tr.speech_quality(rel))
        job.setdefault("warnings", []).append(
            f"Clip {index + 1}: the speech isn't clear (another language or crowd noise), "
            "so it has no captions; labels explain the moment instead")
        style = dc_replace(style, captions=False, jump_cuts=False)
        rel = []

    keep = [(0.0, dur)]
    if style.jump_cuts and len(rel) >= 4:
        keep = jump_cut_ranges(rel, dur, quiet_frames(src, ls, dur))
    teaser_len = 0.0
    flash = bool(c.teaser) and c.end - c.start > c.teaser[1] - c.start + 0.5
    if c.teaser:                                  # hook-first: cold open, then rewind
        ta, tb = c.teaser[0] - c.start, c.teaser[1] - c.start
        # loop: the set-up stops where the clip opened | flash: it plays the moment in full
        context = list(keep) if flash else [(a, min(b, ta)) for a, b in keep if a < ta - 0.05]
        keep = [(ta, tb)] + context
        teaser_len = tb - ta
    n_jump = len(keep) - 1 - (1 if c.teaser else 0)
    style = vary_style(style, job, index)
    keep, extra = edit_layer(c, keep, style, style.hard_cap or (style.max_len + 6), flash, c.start)
    out_dur = sum((k[1] - k[0]) / (k[2] if len(k) > 2 and k[2] else 1.0) for k in keep)
    hp = humor_layer(job, c, style, extra, keep, c.start, words if trusted else [], out_dur, index)
    kind_hook(job, c, hp["kind"], index)
    extra["labels"] += moment_labels(c, extra, keep, teaser_len, out_dur, flash,
                                     stream_context(job))
    marks = action_marks(src, c, rplan, extra, keep, offset)
    if not rel and style.captions:
        warns = job.setdefault("warnings", [])
        warns.append(f"Clip {index + 1}: no speech found in this moment, so it has no captions "
                     "(check the log for a Whisper error)")
    mapped = []
    for w in rel:
        s, e = map_time(w["s"], keep, flash), map_time(min(w["e"], dur), keep, flash)
        if s is not None:
            mapped.append({"w": w["w"], "s": s, "e": e if e is not None and e > s else s + 0.25})
    mapped.sort(key=lambda w: w["s"])

    # punch-ins on the peak + the next-highest spike (not during the hook)
    seg = curve[int(c.start):int(c.end)]
    punches: list[float] = []
    if seg.size:
        for k in np.argsort(seg)[::-1]:
            t = map_time(float(k), keep, flash)
            if t is None or t < max(2.5, teaser_len + 0.5) or t > out_dur - 1:
                continue
            if all(abs(t - p) > 6 for p in punches):
                punches.append(t)
            if len(punches) >= 2:
                break
    boom = punches[0] if punches else None
    if c.teaser:                                  # the impact is the opening frame
        boom = min(0.3, teaser_len / 2)
        punches = [boom] + punches[:1]
    if extra["impact"] is not None:               # the freeze is the big hit
        boom = extra["impact"]
        punches = [boom] + [p for p in punches if abs(p - boom) > 3][:1]

    stem = f"clip_{index + 1:02d}"
    ass_path, overlays = None, []
    if (mapped and style.captions) or c.hook or extra["quotes"] or extra["chat"] or extra["tags"]:
        ass_text, overlays = build_ass(style, mapped if style.captions else [], out_dur, c.hook,
                                       seed=index, labels=extra["labels"], chat=extra["chat"],
                                       quotes=extra["quotes"], tags=extra["tags"])
        ass_path = d / f"{stem}.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
    bleeps = bleep_ranges(mapped) if style.censor else []
    out = d / f"{stem}.mp4"
    # music cues replace the full bed: music only where the moment lands
    track = None if hp["cues"] else clip_track(job, c, style, index, " ".join(w["w"] for w in rel), curve)
    overlays = overlays + reaction_overlay(hp, boom, out_dur, beside=bool(marks))
    payoff_at = map_time(c.peak - c.start, keep, flash)
    vo_info, vo_parts = make_voiceover(job, c, style, d, stem, out_dur, teaser_len, payoff_at)
    look = look_for_mood(style.look, track.mood if track else music_lib.choose_mood(
        "auto", " ".join(w["w"] for w in rel) + " " + (c.hook or ""), "", 0.0))
    style = dc_replace(style, look=look, sfx_boom=style.sfx_boom and not hp["replace_boom"])
    render_clip(src, out, ls, le, rplan, style, ass_path, punches, boom,
                keep=keep, overlays=overlays, bleeps=bleeps,
                music=track.path if track else None, voiceover=vo_parts,
                holds=extra["holds"], sfx_events=extra["sfx"], music_cues=hp["cues"], marks=marks)
    thumbnail(out, (boom or out_dur / 2), d / f"{stem}.jpg")

    # exports: subtitles + upload text
    (d / f"{stem}.srt").write_text(build_srt(mapped, censor=style.censor), encoding="utf-8")
    (d / f"{stem}.txt").write_text(upload_text(c, track, cue_tracks(hp)), encoding="utf-8")
    (d / f"{stem}.words.json").write_text(json.dumps(words), encoding="utf-8")
    clip = c.to_dict()
    clip.update({"index": index + 1, "file": out.name, "thumb": f"{stem}.jpg",
                 "srt": f"{stem}.srt", "txt": f"{stem}.txt", "layout": rplan.layout, "layout_note": rplan.note,
                 "style": style.key, "out_length": round(out_dur, 2),
                 "jump_cuts": n_jump,
                 "hook_first": bool(c.teaser),
                 "edit_fx": {"impact": extra["impact"], "replay": bool(extra["tags"]),
                             "quotes": len(extra["quotes"]), "chat_card": bool(extra["chat"]),
                             "moment": hp["kind"], "sfx": [n for _, n in extra["sfx"]],
                             "labels": [lb["text"] for lb in extra["labels"]],
                             "marked": bool(marks)},
                 "captions_off": "speech unclear" if unclear else None,
                 "music": track.to_dict() if track else None, "music_cues": cue_tracks(hp),
                 "voiceover": vo_info,
                 "transcript": " ".join(w["w"] for w in rel)[:1200],
                 "media": src.name, "offset": offset})
    return clip


def render_story(job: dict, src: pathlib.Path, offset: float, c: Candidate,
                 words: list[dict], curve: np.ndarray, index: int, style) -> dict | None:
    """Story edit: the story's moments back to back (source order), a glitch / whip /
    light-leak transition on each cut, glow captions, the chat-replay card with its
    label, punch-in + boom on the peak. None if the video doesn't cover the story."""
    d = job_dir(job["id"])
    stem = f"clip_{index + 1:02d}"
    vs, ve = video_span(src)
    m_lo, m_hi = vs + offset, ve + offset - 0.05
    segs = [(max(a, m_lo), min(b, m_hi)) for a, b in c.story["segments"]]
    segs = [(a, b) for a, b in segs if b - a > 0.4]
    if len(segs) < 2:
        return None
    s0, s1 = segs[0][0], segs[-1][1]
    ls, span = s0 - offset, s1 - s0
    keep = [(a - s0, b - s0) for a, b in segs]
    style = vary_style(style, job, index)
    keep, extra = edit_layer(c, keep, style, style.max_len + 6, False, s0)
    out_dur = sum((k[1] - k[0]) / (k[2] if len(k) > 2 and k[2] else 1.0) for k in keep)
    hp = humor_layer(job, c, style, extra, keep, s0, words, out_dur, index)
    cuts = [round(t, 3) for t in (map_time(a - s0, keep) for a, _ in segs[1:]) if t is not None]
    rel = [{"w": w["w"], "s": w["s"] - s0, "e": w["e"] - s0}
           for w in words if any(a <= w["s"] < b - 0.05 for a, b in segs)]
    mapped = []
    for w in rel:
        s_, e_ = map_time(w["s"], keep), map_time(w["e"], keep)
        if s_ is not None:
            mapped.append({"w": w["w"], "s": s_, "e": e_ if e_ is not None and e_ > s_ else s_ + 0.25})
    mapped.sort(key=lambda w: w["s"])

    rplan = reframe_plan(src, ls, span, style.layout, None,
                         facecam_rect=tuple(style.facecam_rect) or None,
                         facecam_required=style.facecam_required)
    if rplan.note.startswith("FACECAM NOT FOUND"):
        warns = job.setdefault("warnings", [])
        if rplan.note not in warns:
            warns.append(rplan.note)

    boom = extra["impact"] if extra["impact"] is not None else map_time(c.peak - s0, keep)
    if boom is None or boom < 0.8 or boom > out_dur - 0.8:
        core_a = map_time(max(c.start, s0) - s0, keep)
        boom = min(out_dur - 1.0, (core_a or out_dur / 2) + 2.0)
    punches = [boom]
    jumps = [segs[k + 1][0] - segs[k][1] for k in range(len(segs) - 1)][:len(cuts)]
    trans = story_lib.transitions(cuts, seed=index, jumps=jumps) if style.transitions else []
    trans = [(t, k) for t, k in trans if abs(t - boom) > 0.4]

    chat, labels = extra["chat"], extra["labels"]
    ass_text, overlays = build_ass(style, mapped if style.captions else [], out_dur, c.hook,
                                   seed=index, labels=labels, chat=chat, quotes=extra["quotes"],
                                   tags=extra["tags"])
    ass_path = d / f"{stem}.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    bleeps = bleep_ranges(mapped) if style.censor else []
    out = d / f"{stem}.mp4"
    track = None if hp["cues"] else clip_track(job, c, style, index, " ".join(w["w"] for w in mapped), curve)
    overlays = overlays + reaction_overlay(hp, boom, out_dur)
    style = dc_replace(style, look=look_for_mood(style.look, track.mood if track else None),
                       sfx_boom=style.sfx_boom and not hp["replace_boom"])
    render_clip(src, out, ls, ls + span, rplan, style, ass_path, punches, boom,
                keep=keep, overlays=overlays, bleeps=bleeps,
                music=track.path if track else None, transitions=trans,
                holds=extra["holds"], sfx_events=extra["sfx"], music_cues=hp["cues"])
    thumbnail(out, boom, d / f"{stem}.jpg")
    (d / f"{stem}.srt").write_text(build_srt(mapped, censor=style.censor), encoding="utf-8")
    (d / f"{stem}.txt").write_text(upload_text(c, track, cue_tracks(hp)), encoding="utf-8")
    (d / f"{stem}.words.json").write_text(
        json.dumps([w for w in words if s0 - 3 <= w["s"] <= s1 + 3]), encoding="utf-8")
    clip = c.to_dict()
    clip.update({"index": index + 1, "file": out.name, "thumb": f"{stem}.jpg",
                 "srt": f"{stem}.srt", "txt": f"{stem}.txt", "layout": rplan.layout,
                 "layout_note": rplan.note, "style": style.key, "out_length": round(out_dur, 2),
                 "jump_cuts": 0, "hook_first": False,
                 "story_info": {"moments": len(segs), "transitions": [k for _, k in trans],
                                "chat_card": bool(chat),
                                "label": labels[0]["text"] if labels else ""},
                 "music": track.to_dict() if track else None, "music_cues": cue_tracks(hp),
                 "moment": hp["kind"], "voiceover": None,
                 "transcript": " ".join(w["w"] for w in mapped)[:1200],
                 "media": src.name, "offset": offset})
    return clip


def render_beat_edit(job: dict, src: pathlib.Path, offset: float, c: Candidate,
                     index: int, style) -> dict:
    """skslayed-style edit: shots cut on the music's beat, slow-mo + freeze on the
    punchline, sigma tail of the main character, music only (see beatedit.py)."""
    d = job_dir(job["id"])
    stem = f"clip_{index + 1:02d}"
    track = clip_track(job, c, style, index)
    if track is not None and track.bpm:            # generated: the grid is known exactly
        bpm = track.bpm
        beats = [i * 60.0 / bpm for i in range(int(120 * bpm / 60))]
    else:
        bpm, beats = beat_times(track.path) if track else (0.0, [])
    vs, ve = video_span(src)
    m_lo, m_hi = vs + offset, ve + offset - 0.05
    lo = max(m_lo, c.start - 30)
    hi = min(m_hi, c.end + 30)
    tail_rel, matched = beatedit.closeups(src, lo - offset, hi - offset, c.peak - offset)
    tail_abs = [t + lo for t in tail_rel]
    scenes = [t + offset for t in detect_scenes(src, c.start - offset, c.end - offset)]
    cap = min(style.max_len, style.hard_cap or style.max_len)
    e = beatedit.plan(c.start, c.end, c.peak, bpm, beats, scenes, tail_abs,
                      min_len=min(style.min_len, cap), max_len=cap, hook_first=style.hook_first,
                      media_lo=m_lo, media_hi=m_hi, tail_matched=matched)
    ls, le = e.lo - offset, e.hi - offset
    rplan = reframe_plan(src, ls, le - ls, style.layout, None)
    ass_path, overlays = None, []
    if c.hook:
        ass_text, overlays = build_ass(style, [], e.length, c.hook)
        ass_path = d / f"{stem}.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
    out = d / f"{stem}.mp4"
    flashes = [t for t in e.cuts if e.tail_at is not None and t >= e.tail_at - 0.01]
    style = dc_replace(style, look=look_for_mood(style.look, track.mood if track else "phonk"))
    render_clip(src, out, ls, le, rplan, style, ass_path, [], e.punch_at,
                keep=e.keep, overlays=overlays, music=track.path if track else None,
                pulses=e.pulses, flashes=flashes, tail_at=e.tail_at)
    thumbnail(out, e.punch_at + 0.1, d / f"{stem}.jpg")
    (d / f"{stem}.srt").write_text("", encoding="utf-8")
    (d / f"{stem}.txt").write_text(upload_text(c, track), encoding="utf-8")
    (d / f"{stem}.words.json").write_text("[]", encoding="utf-8")
    if not track:
        warns = job.setdefault("warnings", [])
        msg = "BEAT EDIT WITHOUT MUSIC: cut on a 140 BPM grid with no track - add phonk to music/phonk"
        if msg not in warns:
            warns.append(msg)
    clip = c.to_dict()
    clip.update({"index": index + 1, "file": out.name, "thumb": f"{stem}.jpg",
                 "srt": f"{stem}.srt", "txt": f"{stem}.txt", "layout": rplan.layout,
                 "layout_note": rplan.note, "style": style.key, "out_length": e.length,
                 "jump_cuts": 0, "hook_first": style.hook_first,
                 "beat_edit": {"bpm": e.bpm, "shots": len(e.keep), "punch_at": e.punch_at,
                               "tail_at": e.tail_at, "tail_shots": sum(1 for k in e.keep if 0 < k[2] < 1) - 1,
                               "tail_matched": e.tail_matched},
                 "music": track.to_dict() if track else None, "voiceover": None,
                 "transcript": "", "media": src.name, "offset": offset})
    return clip


def make_voiceover(job: dict, c: Candidate, style, d: pathlib.Path, stem: str, out_dur: float,
                   teaser_len: float, payoff_at: float | None) -> tuple[dict | None, list[dict]]:
    """Write + speak the clip's voiceover script if the style asks for one. Never fatal:
    a missing engine or a TTS error renders the clip without it and warns on the job."""
    if not style.voiceover:
        return None, []
    warns = job.setdefault("warnings", [])
    engine = vo_lib.resolve(style.voiceover)
    if engine is None:
        st = vo_lib.status()
        why = "; ".join(f"{k}: {v}" for k, v in st.items()
                        if style.voiceover in ("auto", k))
        msg = f"VOICEOVER OFF: no local TTS engine ready ({why})"
        if msg not in warns:
            warns.append(msg)
        log.warning(msg)
        return None, []
    v = job.get("video") or {}
    lines = c.vo_lines or vo_lib.write_script(
        c.category, judge.creator_name({"channel": v.get("channel", "")}),
        judge.clean_topic(v.get("title", "")), f"{music_seed(job)}:{c.start:.1f}")
    durs, wavs = {}, {}
    try:
        for key, text in lines.items():
            if text and text.strip():
                wavs[key] = d / f"{stem}.vo_{key}.wav"
                durs[key] = vo_lib.synth(text.strip(), wavs[key], engine, style.vo_voice, style.vo_speed)
    except Exception as e:  # noqa: BLE001
        msg = f"VOICEOVER FAILED ({engine}): {e}"
        if msg not in warns:
            warns.append(msg)
        log.warning(msg)
        return None, []
    placed = vo_lib.place(lines, durs, out_dur, teaser_len, payoff_at)
    parts = [{"wav": wavs[k], "at": at, "dur": durs[k]} for k, at in placed]
    info = {"engine": engine, "script": lines,
            "lines": [{"key": k, "text": lines[k], "at": at, "dur": round(durs[k], 2)} for k, at in placed]}
    return info, parts


def fit_to_video(c: Candidate, src: pathlib.Path, offset: float) -> None:
    """Keep the clip inside the part of `src` that really has video (a short section
    download used to leave the end of a clip black). Shifts the clip back if it can, so
    the length and the peak are kept; otherwise trims the end."""
    vs, ve = video_span(src)
    vs, ve = vs + offset, ve + offset - 0.05
    if c.start >= vs and c.end <= ve:
        return
    length = c.end - c.start
    if c.end > ve:
        c.end = ve
        c.start = max(vs, min(c.start, ve - length))
    if c.start < vs:
        c.start = vs
        c.end = min(ve, vs + length)
    log.warning("Clip moved to %.1f-%.1f: the source video only covers %.1f-%.1f",
                c.start, c.end, vs, ve)
    if c.end - c.start < 3:
        raise RuntimeError("The downloaded video for this clip is too short")


FLASH = 1.2      # seconds: a camera cut this close to the clip's edge leaves a flash frame


def flash_frame_trim(scenes_rel: list[float], words: list[dict], c: Candidate,
                     min_len: float) -> tuple[float, float]:
    """(head, tail) seconds to drop so the clip starts and ends on a camera cut instead of
    flashing a fraction of a second of the neighbouring shot. Never cuts into a word."""
    dur = c.end - c.start
    spoken = [(w["s"] - c.start, w["e"] - c.start) for w in words
              if w["e"] > c.start and w["s"] < c.end]
    head = 0.0
    for t in sorted(scenes_rel):
        if 0.05 < t <= FLASH and all(s >= t - 0.05 for s, _ in spoken):
            head = t
    tail = 0.0
    for t in sorted(scenes_rel, reverse=True):
        if dur - FLASH <= t < dur - 0.05 and all(e <= t + 0.05 for _, e in spoken):
            tail = dur - t
    if dur - head - tail < min(min_len, dur) - 2 * FLASH:
        return 0.0, 0.0
    return round(head, 3), round(tail, 3)


def clip_track(job: dict, c: Candidate, style, index: int, text: str = "",
               curve: np.ndarray | None = None) -> "music_lib.Track | None":
    """The music bed for one clip: the style's mood, or for "auto" the mood of this clip
    (its words, hook and title, and how hyped it is); your own track for that mood if
    music/<mood>/ has one, else ClipsZone's generated copyright-free track."""
    energy = 0.0
    if curve is not None and len(curve):
        i = int(min(max(c.peak, 0), len(curve) - 1))
        energy = float(np.clip(curve[i], 0, 1))
    mood = music_lib.choose_mood(style.music_mood, " ".join([text, c.hook or "", c.title or ""]),
                                 style.music_default, energy, tuple(style.music_moods))
    if style.beat_edit and mood not in ("phonk", "hype", "epic", "funk"):
        mood = "phonk"
    if mood == "phonk" and not music_lib.tracks("phonk") and style.vary_music:
        mood = ("phonk", "funk")[clip_variant(job, index) % 2]   # drift phonk / funk montagem
    track = music_lib.select(mood, music_seed(job), index)
    if track is not None:
        log.info("Clip %d music: %s (%s%s)", index + 1, track.name, track.mood,
                 ", generated" if track.generated else "")
    return track


def music_seed(job: dict) -> str:
    """Stable per source video, so re-renders and re-runs pick the same tracks."""
    v, src = job.get("video") or {}, job.get("source") or {}
    return str(v.get("id") or src.get("url") or src.get("name") or job["id"])


def upload_text(c: Candidate, track: "music_lib.Track | None", cues: list[dict] | None = None) -> str:
    """The upload pack: title, description (with the music credit) and a MUSIC section."""
    desc = c.caption
    music = "none"
    if track is not None:
        line = f"Music: {track.name}" + (f" - {track.credit}" if track.credit else "")
        desc = f"{desc}\n\n{line}"
        music = (f"{track.name} ({track.mood}/{track.path.name})\n"
                 + (f"Credit: {track.credit}" if track.credit
                    else "Credit: NOT FOUND - add this file to the folder's LICENSES.txt"))
    elif cues:
        seen, lines, info = set(), [], []
        for q in cues:
            if q.get("name") in seen:
                continue
            seen.add(q.get("name"))
            lines.append(f"Music: {q.get('name')}" + (f" - {q['credit']}" if q.get("credit") else ""))
            info.append(f"{q.get('name')} ({q['mood']}, at {q['at']:.1f}s for {q['dur']:.1f}s)\n"
                        + (f"Credit: {q['credit']}" if q.get("credit")
                           else "Credit: NOT FOUND - add this file to the folder's LICENSES.txt"))
        desc = desc + "\n\n" + "\n".join(lines)
        music = "\n".join(info)
    return f"TITLE:\n{c.title}\n\nDESCRIPTION:\n{desc}\n\nMUSIC:\n{music}\n"


def rerender(job: dict, index: int, changes: dict) -> dict:
    """Re-render one clip with a new hook / title / style / trim."""
    d = job_dir(job["id"])
    clip = next(c for c in job["clips"] if c["index"] == index)
    src = d / clip.get("media", "")
    if not src.exists():
        src = pathlib.Path(job["source"].get("path", ""))
    offset = float(clip.get("offset", 0.0))
    words = json.loads((d / f"clip_{index:02d}.words.json").read_text(encoding="utf-8"))
    media_len = probe(src)["duration"]
    start = max(offset, float(changes.get("start", clip["start"])))
    end = min(offset + media_len, float(changes.get("end", clip["end"])))
    if end - start < 3:
        raise ValueError("Clip too short")
    c = Candidate(start, end, float(clip["peak"]), float(clip["score"]), clip.get("reasons", {}),
                  title=changes.get("title", clip.get("title", "")),
                  hook=changes.get("hook", clip.get("hook", "")),
                  caption=clip.get("caption", ""), hashtags=clip.get("hashtags", []),
                  category=clip.get("category", ""), ai_score=clip.get("ai_score"),
                  vo_lines=changes.get("vo_lines") or (clip.get("voiceover") or {}).get("script"),
                  story=None if ("start" in changes or "end" in changes) else clip.get("story"))
    if "title" in changes:
        c.caption = c.caption.replace(clip.get("title", ""), c.title, 1)
    overrides = style_overrides({**job["options"], **changes})
    style = get_style(changes.get("style", clip.get("style", "streamer")), overrides,
                      profiles.get(job["options"].get("profile")))
    enforce_cap(c, style.hard_cap)
    curve = np.load(d / "curve.npy")
    sil_p = d / "silence.npy"
    silence = np.load(sil_p) if sil_p.exists() else None
    new = render_candidate(job, src, offset, c, words, curve, silence, index - 1, style)
    new["version"] = clip.get("version", 1) + 1
    job["clips"] = [new if x["index"] == index else x for x in job["clips"]]
    save_job(job)
    return new
