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

from . import config, llm, pipeline, youtube
from .styles import STYLES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
app = FastAPI(title="ClipsZone")
# Video work is CPU-heavy: process one job at a time, queue the rest.
executor = ThreadPoolExecutor(max_workers=1)


class ChannelReq(BaseModel):
    url: str
    limit: int = Field(24, ge=1, le=100)


class JobReq(BaseModel):
    url: str
    style: str = "streamer"
    n_clips: int = Field(5, ge=1, le=20)
    min_len: float | None = None
    max_len: float | None = None
    use_llm: str = "auto"
    language: str | None = None


class BatchReq(BaseModel):
    urls: list[str]
    style: str = "streamer"
    n_clips: int = Field(3, ge=1, le=20)
    use_llm: str = "auto"


class RerenderReq(BaseModel):
    hook: str | None = None
    title: str | None = None
    style: str | None = None
    start: float | None = None
    end: float | None = None


def _submit(job: dict) -> dict:
    executor.submit(pipeline.run_job, job)
    return job


def _opts(r) -> dict:
    if r.style not in STYLES:
        raise HTTPException(400, f"Unknown style {r.style}")
    return {k: getattr(r, k, None) for k in ("style", "n_clips", "min_len", "max_len", "use_llm", "language")}


@app.get("/api/status")
def status():
    return {"llm": llm.available(), "whisper": config.WHISPER_MODEL,
            "claude_model": config.CLAUDE_MODEL,
            "music": {d.name: len([p for p in d.glob("*") if p.is_file() and not p.name.startswith(".")])
                      for d in config.MUSIC_DIR.iterdir() if d.is_dir()}}


@app.get("/api/styles")
def styles():
    return [s.to_dict() for s in STYLES.values()]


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
    return [create_job(JobReq(url=u, style=req.style, n_clips=req.n_clips, use_llm=req.use_llm))
            for u in req.urls[:20]]


@app.post("/api/upload")
def upload(file: UploadFile = File(...), style: str = Form("streamer"), n_clips: int = Form(5),
           use_llm: str = Form("auto"), language: str = Form("")):
    if style not in STYLES:
        raise HTTPException(400, "Unknown style")
    name = re.sub(r"[^\w.\- ]", "_", pathlib.Path(file.filename or "video.mp4").name)
    job = pipeline.new_job({"type": "file", "name": pathlib.Path(name).stem},
                           {"style": style, "n_clips": n_clips, "use_llm": use_llm,
                            "language": language or None})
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


@app.get("/media/{job_id}/{name}")
def media(job_id: str, name: str, download: int = 0):
    if not re.fullmatch(r"[\w\-]+", job_id) or not re.fullmatch(r"clip_\d+\.(mp4|jpg)", name):
        raise HTTPException(404)
    p = pipeline.job_dir(job_id) / name
    if not p.exists():
        raise HTTPException(404)
    if download:
        j = pipeline.load_job(job_id) or {}
        idx = int(re.search(r"\d+", name).group())
        clip = next((c for c in j.get("clips", []) if c["index"] == idx), {})
        title = re.sub(r"[^\w\- ]", "", clip.get("title") or name)[:60].strip() or "clip"
        return FileResponse(p, filename=f"{title}.mp4")
    return FileResponse(p)


app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
