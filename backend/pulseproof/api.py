"""FastAPI app: upload a video, stream analysis events over Server-Sent Events."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from . import config, pipeline, quick

log = logging.getLogger("pulseproof")
app = FastAPI(title="PulseProof API")
# The extension calls from its service worker (origin chrome-extension://<id>), the website from :5173.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_origin_regex=r"^chrome-extension://[a-p]{32}$", allow_methods=["*"], allow_headers=["*"])

QUICK_CACHE: dict[str, dict] = {}
QUICK_MAX_BYTES = 12 * 1024 * 1024


@app.on_event("startup")
async def _warm():
    await asyncio.to_thread(quick.warmup)


@app.post("/api/quick")
async def quick_check(request: Request):
    """Fast verdict for the browser extension. Body: {key, platform, sequence:[jpeg b64], stills:[jpeg b64], text:{...}}"""
    body = await request.body()
    if len(body) > QUICK_MAX_BYTES:
        raise HTTPException(413, "Payload too large")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Expected a JSON object")
    key = str(payload.get("key") or "")[:300]
    if key and key in QUICK_CACHE and not payload.get("prior_windows"):
        return {**QUICK_CACHE[key], "cached": True}
    result = await quick.analyse(payload)
    if key and result.get("final"):
        if len(QUICK_CACHE) > 2000:
            QUICK_CACHE.clear()
        QUICK_CACHE[key] = result
    return result

ALLOWED_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


@dataclass
class Job:
    id: str
    sha: str
    events: list[dict] = field(default_factory=list)
    finished: bool = False
    signal: asyncio.Event = field(default_factory=asyncio.Event)

    def push(self, ev: dict) -> None:
        # Always called on the event-loop thread, so no lock is needed.
        self.events.append(ev)
        self.signal.set()


JOBS: dict[str, Job] = {}
BY_SHA: dict[str, str] = {}  # same file uploaded again -> replay the finished job (cache)


@app.get("/api/health")
async def health():
    return {"ok": True, "gemini": bool(config.GEMINI_API_KEY()), "nvidia": bool(config.NVIDIA_API_KEY()),
            "gemini_model": config.GEMINI_MODEL, "agent_models": [config.DR_PULSE_MODEL, config.SHERLOCK_MODEL],
            "max_seconds": config.MAX_SECONDS}


async def _run_job(job: Job, path: Path) -> None:
    try:
        await pipeline.run(path, job.push)
    except Exception as e:  # report failure to the browser instead of hanging
        log.exception("analysis failed")
        job.push({"type": "error", "message": f"Analysis failed: {e}"})
    finally:
        job.finished = True
        job.push({"type": "done"})
        path.unlink(missing_ok=True)  # don't keep user videos


@app.post("/api/analyze")
async def analyze(file: UploadFile):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"Unsupported file type {ext or '(none)'}; upload a video ({', '.join(sorted(ALLOWED_EXT))})")
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex[:12]
    path = config.UPLOAD_DIR / f"{job_id}{ext}"
    h = hashlib.sha256()
    size = 0
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with path.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                path.unlink(missing_ok=True)
                raise HTTPException(413, f"File larger than {config.MAX_UPLOAD_MB} MB")
            h.update(chunk)
            out.write(chunk)
    sha = h.hexdigest()
    cached = BY_SHA.get(sha)
    if cached and JOBS.get(cached) and JOBS[cached].finished and not any(e["type"] == "error" for e in JOBS[cached].events):
        path.unlink(missing_ok=True)
        return {"job_id": cached, "cached": True}
    job = Job(job_id, sha)
    JOBS[job_id] = job
    BY_SHA[sha] = job_id
    asyncio.create_task(_run_job(job, path))
    return {"job_id": job_id, "cached": False}


@app.get("/api/jobs/{job_id}/events")
async def events(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")

    async def gen():
        i = 0
        while True:
            if i < len(job.events):
                ev = job.events[i]
                i += 1
                yield f"data: {json.dumps(ev, default=str)}\n\n"
                continue
            if job.finished:
                return
            job.signal.clear()
            try:
                await asyncio.wait_for(job.signal.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
