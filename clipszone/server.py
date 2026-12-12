"""ClipsZone web server.   Run:  python -m clipszone  (then open http://localhost:8000)"""
from __future__ import annotations

import logging
import pathlib
import re
import shutil
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, llm, local_llm, pipeline, profiles, youtube
from . import voiceover as vo_lib
from .styles import STYLES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
app = FastAPI(title="ClipsZone")
# Video work is CPU-heavy: process one job at a time, queue the rest.
executor = ThreadPoolExecutor(max_workers=1)


class ChannelReq(BaseModel):
    url: str
    limit: int = Field(24, ge=1, le=100)


AUTO_STYLE = {"key": "auto", "name": "Auto (detect)",
              "description": "Looks at the video (live chat, faces, talking, scene cuts, title) "
                             "and picks the right edit style for each video automatically."}
JUDGES = ("auto", "local", "ollama", "claude")


class JobReq(BaseModel):
    url: str
    style: str = "auto"
    n_clips: int = Field(5, ge=1, le=20)
    min_len: float | None = None
    max_len: float | None = None
    judge: str = "auto"
    language: str | None = None
    jump_cuts: bool | None = None
    emoji: bool | None = None
    censor: bool | None = None
    hook_first: bool | None = None
    story: bool | None = None
    voiceover: str | None = None
    vo_voice: str | None = None
    fps: int | None = Field(None, ge=24, le=60)
    music: str | None = None
    profile: str | None = None


class BatchReq(JobReq):
    url: str = ""
    urls: list[str]


class RerenderReq(BaseModel):
    vo_lines: dict[str, str] | None = None
    hook: str | None = None
    title: str | None = None
    style: str | None = None
    start: float | None = None
    end: float | None = None
    jump_cuts: bool | None = None
    emoji: bool | None = None
    censor: bool | None = None


def _submit(job: dict) -> dict:
    executor.submit(pipeline.run_job, job)
    return job


OPTION_KEYS = ("style", "n_clips", "min_len", "max_len", "judge", "language", "jump_cuts",
               "emoji", "censor", "hook_first", "story", "voiceover", "vo_voice", "fps", "music", "profile")


def _opts(r) -> dict:
    if r.style != "auto" and r.style not in STYLES:
        raise HTTPException(400, f"Unknown style {r.style}")
    if r.judge not in JUDGES:
        raise HTTPException(400, f"Unknown judge {r.judge}")
    if getattr(r, "profile", None) and r.profile.lower() not in profiles.load_all():
        raise HTTPException(400, f"Unknown profile {r.profile}")
    return {k: getattr(r, k, None) for k in OPTION_KEYS}


@app.get("/api/status")
def status():
    return {"llm": llm.available(), "ollama": local_llm.available(),
            "ollama_model": config.OLLAMA_MODEL, "judge": config.JUDGE,
            "whisper": config.WHISPER_MODEL, "claude_model": config.CLAUDE_MODEL,
            "tts": vo_lib.status(),
            "music": {d.name: len([p for p in d.glob("*") if p.is_file() and not p.name.startswith(".")])
                      for d in config.MUSIC_DIR.iterdir() if d.is_dir()}}


@app.get("/api/profiles")
def list_profiles():
    return [p.to_dict() for p in profiles.load_all().values()]


@app.get("/api/styles")
def styles():
    return [AUTO_STYLE] + [s.to_dict() for s in STYLES.values()]


@app.post("/api/channel")
def channel(req: ChannelReq):
    try:
        vids = youtube.list_channel_videos(req.url, req.limit)
    except Exception as e:
        raise HTTPException(400, f"Could not read channel: {e}")
    if not vids:
        raise HTTPException(404, "No long videos or streams found on that channel")
    return {"videos": vids}


@app.post("/api/jobs")
def create_job(req: JobReq):
    if not youtube.is_youtube_url(req.url):
        raise HTTPException(400, "Paste a YouTube video / stream URL")
    return _submit(pipeline.new_job({"type": "youtube", "url": req.url.strip()}, _opts(req)))


@app.post("/api/jobs/batch")
def create_batch(req: BatchReq):
    base = req.model_dump(exclude={"urls", "url"})
    return [create_job(JobReq(url=u, **base)) for u in req.urls[:20]]


@app.post("/api/upload")
def upload(file: UploadFile = File(...), style: str = Form("auto"), n_clips: int = Form(5),
           judge: str = Form("auto"), language: str = Form(""), jump_cuts: str = Form(""),
           emoji: str = Form(""), censor: str = Form(""), music: str = Form(""),
           profile: str = Form(""), hook_first: str = Form(""), voiceover: str = Form(""),
           vo_voice: str = Form(""), fps: str = Form(""), story: str = Form("")):
    tri = lambda v: None if v == "" else v.lower() in ("1", "true", "on", "yes")  # noqa: E731
    req = JobReq(url="", style=style, n_clips=n_clips, judge=judge, language=language or None,
                 jump_cuts=tri(jump_cuts), emoji=tri(emoji), censor=tri(censor),
                 hook_first=tri(hook_first), story=tri(story), voiceover=voiceover or None,
                 vo_voice=vo_voice or None, fps=int(fps) if fps.strip().isdigit() else None, music=music if music else None, profile=profile or None)
    opts = _opts(req)
    name = re.sub(r"[^\w.\- ]", "_", pathlib.Path(file.filename or "video.mp4").name)
    job = pipeline.new_job({"type": "file", "name": pathlib.Path(name).stem}, opts)
    dest = pipeline.job_dir(job["id"]) / ("source" + (pathlib.Path(name).suffix or ".mp4"))
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)
    job["source"]["path"] = str(dest)
    pipeline.save_job(job)
    return _submit(job)


@app.get("/api/jobs")
def jobs():
    return [{k: j.get(k) for k in ("id", "created", "status", "progress", "message", "video",
                                   "options", "error")} | {"n": len(j.get("clips", []))}
            for j in pipeline.list_jobs()]


@app.post("/api/jobs/{job_id}/resume")
def resume(job_id: str):
    """Re-run a failed job, reusing its downloads, analysis, transcripts and finished clips."""
    j = pipeline.load_job(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    if j["status"] in ("queued", "running"):
        raise HTTPException(400, "Job is still running")
    if j["status"] == "done":
        return j
    j["status"] = "queued"
    j["message"] = "Resuming"
    pipeline.save_job(j)
    executor.submit(pipeline.resume_job, j)
    return j


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    j = pipeline.load_job(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@app.delete("/api/jobs/{job_id}")
def delete(job_id: str):
    pipeline.delete_job(job_id)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/clips/{index}")
def rerender(job_id: str, index: int, req: RerenderReq):
    j = pipeline.load_job(job_id)
    if not j or j["status"] != "done":
        raise HTTPException(400, "Job not finished")
    changes = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        return pipeline.rerender(j, index, changes)
    except StopIteration:
        raise HTTPException(404, "Clip not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/media/{job_id}/{name}")
def media(job_id: str, name: str, download: int = 0):
    if not re.fullmatch(r"[\w\-]+", job_id) or not re.fullmatch(r"clip_\d+\.(mp4|jpg|srt|txt)", name):
        raise HTTPException(404)
    p = pipeline.job_dir(job_id) / name
    if not p.exists():
        raise HTTPException(404)
    if download:
        j = pipeline.load_job(job_id) or {}
        idx = int(re.search(r"\d+", name).group())
        clip = next((c for c in j.get("clips", []) if c["index"] == idx), {})
        title = re.sub(r"[^\w\- ]", "", clip.get("title") or name)[:60].strip() or "clip"
        return FileResponse(p, filename=f"{title}{p.suffix}")
    return FileResponse(p)


app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
