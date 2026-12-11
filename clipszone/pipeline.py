"""The clipping pipeline: source -> signals -> best moments -> rendered Shorts."""
from __future__ import annotations

import json
import logging
import pathlib
import shutil
import threading
import time
import traceback
import uuid
from typing import Any

import numpy as np

from . import config, llm, youtube
from .captions import build_ass
from .reframe import plan as reframe_plan, probe
from .render import render_clip, thumbnail
from .scoring import Candidate, fuse, pick_clips
from .signals import audio as audio_sig
from .signals import chat as chat_sig
from .signals import comments as comments_sig
from .signals import heatmap as heatmap_sig
from .signals import transcript as tr
from .signals.scenes import detect_scenes
from .styles import get_style

log = logging.getLogger("clipszone")
_lock = threading.Lock()
WHISPER_FULL_MAX = 25 * 60     # transcribe whole video only if shorter than this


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
        except Exception:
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
        getattr(log, "warning" if level == "warn" else "info")("[%s] %s", self.job["id"], msg)
        save_job(self.job)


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
        job["error"] = f"{type(e).__name__}: {e}"
        rep(f"Failed: {e}", level="error")
        log.error(traceback.format_exc())
    save_job(job)
    return job


def _run(job: dict, rep: Reporter) -> None:
    d = job_dir(job["id"])
    opts = job["options"]
    style = get_style(opts.get("style", "streamer"))
    n_clips = int(opts.get("n_clips", 5))
    min_len = float(opts.get("min_len") or style.min_len)
    max_len = float(opts.get("max_len") or style.max_len)
    language = opts.get("language") or None
    src = job["source"]

    info: dict[str, Any] = {}
    words: list[dict] = []
    chat_msgs: list = []

    # 1. Source ---------------------------------------------------------------
    if src["type"] == "youtube":
        url = src["url"]
        rep("Reading video info, heatmap and comments", 0.02)
        try:
            info = youtube.fetch_info(url, with_comments=True)
        except Exception as e:  # comments can fail - retry without
            rep(f"Comments unavailable ({e}); continuing", level="warn")
            info = youtube.fetch_info(url, with_comments=False)
        job["video"] = {"title": info.get("title", ""), "channel": info.get("channel", ""),
                        "duration": info.get("duration"), "id": info.get("id"),
                        "views": info.get("view_count"), "was_live": info.get("was_live")}
        save_job(job)
        rep("Downloading video", 0.05)
        video = youtube.download_video(url, d, progress=lambda m: rep(m, level="debug"))
        if info.get("was_live") or info.get("live_status") == "was_live":
            rep("Downloading live chat replay", 0.25)
            chat_path = youtube.download_live_chat(url, d)
            if chat_path:
                chat_msgs = chat_sig.parse_live_chat(chat_path)
                rep(f"Chat replay: {len(chat_msgs)} messages")
        cap = youtube.download_auto_captions(url, d, lang=(language or "en"))
        if cap:
            words = youtube.parse_json3_words(cap)
            rep(f"YouTube captions: {len(words)} words")
    else:
        video = pathlib.Path(src["path"])
        job["video"] = {"title": src.get("name", video.stem), "channel": "", "id": None}

    meta = probe(video)
    duration = meta["duration"]
    job["video"]["duration"] = duration
    n = int(duration)

    # 2. Audio ----------------------------------------------------------------
    rep("Analysing audio energy (screams, laughter, hype)", 0.3)
    samples = audio_sig.load_audio(video)
    af = audio_sig.audio_features(samples)
    del samples

    # 3. Transcript for the whole video (if short enough / no captions) --------
    whisper_ok = config.WHISPER_MODEL != "off"
    if not words and whisper_ok and duration <= WHISPER_FULL_MAX:
        rep("Transcribing speech (Whisper)", 0.35)
        try:
            words = tr.transcribe(video, language=language)
            rep(f"Transcript: {len(words)} words")
        except Exception as e:  # noqa: BLE001
            whisper_ok = False
            rep(f"Whisper unavailable ({type(e).__name__}): captions limited", level="warn")

    # 4. Fuse signals -----------------------------------------------------------
    rep("Finding the most engaging moments", 0.5)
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
    cands = pick_clips(curve, used, max(n_clips * 2, n_clips + 2), min_len, max_len,
                       spans, af.get("silence"))
    if not cands:
        raise RuntimeError("No usable moments found")
    rep(f"Found {len(cands)} candidate moments using: {', '.join(used) or 'nothing'}")

    # 5. Accurate words per candidate (Whisper on just the window) --------------
    cand_words: list[list[dict]] = []
    for i, c in enumerate(cands):
        w = [x for x in words if c.start - 3 <= x["s"] <= c.end + 3]
        if whisper_ok and (not w or src["type"] == "youtube"):
            try:
                rep(f"Transcribing candidate {i + 1}/{len(cands)}", 0.55 + 0.1 * i / len(cands), "debug")
                w = tr.transcribe(video, max(0, c.start - 3), min(duration, c.end + 3), language)
            except Exception as e:  # noqa: BLE001
                whisper_ok = False
                rep(f"Whisper unavailable ({type(e).__name__}); using YouTube captions", level="warn")
        cand_words.append(w)
    all_words = sorted({(x["s"], x["w"]): x for ws in cand_words for x in ws}.values(),
                       key=lambda x: x["s"]) or words

    # 6. AI judgement ----------------------------------------------------------
    use_llm = opts.get("use_llm", config.USE_LLM)
    if use_llm != "off" and all_words and llm.available():
        rep("Claude is judging which moments will go viral", 0.68)
        cands = llm.rerank(cands, all_words, job["video"].get("title", ""),
                           job["video"].get("channel", ""), style.name, min_len)
    for c in cands:
        llm.heuristic_text(c, all_words, job["video"].get("title", ""))
    cands = cands[:n_clips]

    # 7. Render ----------------------------------------------------------------
    job["clips"] = []
    for i, c in enumerate(cands):
        rep(f"Rendering clip {i + 1}/{len(cands)} ({style.name})", 0.72 + 0.27 * i / len(cands))
        clip = render_candidate(job, video, c, all_words, curve, i, style)
        job["clips"].append(clip)
        save_job(job)


def audio_sig_flux(af: dict) -> np.ndarray:
    f = af["flux"]
    if f.size == 0:
        return f
    med = np.median(f) + 1e-6
    return np.clip(f / med - 1.5, 0, 4)


def render_candidate(job: dict, video: pathlib.Path, c: Candidate, words: list[dict],
                     curve: np.ndarray, index: int, style) -> dict:
    d = job_dir(job["id"])
    dur = c.end - c.start
    scenes = detect_scenes(video, c.start, c.end)
    rplan = reframe_plan(video, c.start, dur, style.layout, scenes)
    rel_words = [{"w": w["w"], "s": w["s"] - c.start, "e": w["e"] - c.start}
                 for w in words if c.start <= w["s"] < c.end - 0.05]
    ass_path = None
    if rel_words or c.hook:
        ass_path = d / f"clip_{index + 1:02d}.ass"
        ass_path.write_text(build_ass(style, rel_words, dur, c.hook), encoding="utf-8")
    # punch-in moments: the peak + the next-highest local spike (not in the hook period)
    seg = curve[int(c.start):int(c.end)]
    punches: list[float] = []
    if seg.size:
        order = np.argsort(seg)[::-1]
        for k in order:
            t = float(k)
            if t < 2.5 or t > dur - 1:
                continue
            if all(abs(t - p) > 6 for p in punches):
                punches.append(t)
            if len(punches) >= 2:
                break
    boom = punches[0] if punches else None
    out = d / f"clip_{index + 1:02d}.mp4"
    render_clip(video, out, c.start, c.end, rplan, style, ass_path, punches, boom)
    thumb = d / f"clip_{index + 1:02d}.jpg"
    thumbnail(out, (boom or dur / 2), thumb)
    (d / f"clip_{index + 1:02d}.words.json").write_text(json.dumps(rel_words), encoding="utf-8")
    clip = c.to_dict()
    clip.update({"index": index + 1, "file": out.name, "thumb": thumb.name, "layout": rplan.layout,
                 "style": style.key, "transcript": " ".join(w["w"] for w in rel_words)[:1200],
                 "source": str(video.name)})
    return clip


def rerender(job: dict, index: int, changes: dict) -> dict:
    """Re-render one clip with a new hook / style / trim."""
    d = job_dir(job["id"])
    clip = next(c for c in job["clips"] if c["index"] == index)
    video = d / clip["source"] if (d / clip["source"]).exists() else pathlib.Path(job["source"].get("path", ""))
    old_start = clip["start"]
    words_rel = json.loads((d / f"clip_{index:02d}.words.json").read_text(encoding="utf-8"))
    abs_words = [{"w": w["w"], "s": w["s"] + old_start, "e": w["e"] + old_start} for w in words_rel]
    if "start" in changes or "end" in changes:   # need words outside the old window
        try:
            if config.WHISPER_MODEL != "off":
                abs_words = tr.transcribe(video, float(changes.get("start", clip["start"])),
                                          float(changes.get("end", clip["end"])))
        except Exception:
            pass
    c = Candidate(float(changes.get("start", clip["start"])), float(changes.get("end", clip["end"])),
                  float(clip["peak"]), float(clip["score"]), clip.get("reasons", {}),
                  title=changes.get("title", clip.get("title", "")),
                  hook=changes.get("hook", clip.get("hook", "")),
                  hashtags=clip.get("hashtags", []), category=clip.get("category", ""),
                  ai_score=clip.get("ai_score"))
    style = get_style(changes.get("style", clip.get("style", "streamer")))
    curve = np.load(d / "curve.npy")
    new = render_candidate(job, video, c, abs_words, curve, index - 1, style)
    new["version"] = clip.get("version", 1) + 1
    job["clips"] = [new if x["index"] == index else x for x in job["clips"]]
    save_job(job)
    return new
