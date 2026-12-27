"""FastAPI app: upload a video, stream analysis events over Server-Sent Events."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, pipeline, temporal, visual

log = logging.getLogger("pulseproof")
app = FastAPI(title="PulseProof API")
# The extension calls from its service worker (origin chrome-extension://<id>), the website from :5173.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_origin_regex=r"^chrome-extension://[a-p]{32}$", allow_methods=["*"], allow_headers=["*"])

SCAN_CACHE: dict[str, dict] = {}
# A hosted CPU box runs one analysis well; more at once just makes every job slow. Extra jobs wait their turn.
RUN_SLOTS = asyncio.Semaphore(config.MAX_CONCURRENT_JOBS)

# Abuse guard for a public, free-tier deployment: anyone can upload, and every analysis costs CPU time and
# Gemini quota. Per-IP and per-day caps keep a script (or a crawler) from burning the hosting credits.
_RECENT: dict[str, deque] = defaultdict(deque)
_DAY = {"day": "", "count": 0}


def _guard(request: Request) -> None:
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    now = time.time()
    q = _RECENT[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= config.MAX_PER_IP_HOUR:
        raise HTTPException(429, f"Limit of {config.MAX_PER_IP_HOUR} analyses per hour reached. Please try again later.")
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if _DAY["day"] != day:
        _DAY.update(day=day, count=0)
    if _DAY["count"] >= config.MAX_PER_DAY:
        raise HTTPException(429, "The demo's daily analysis limit is reached. Please try again tomorrow.")
    q.append(now)
    _DAY["count"] += 1
    if len(_RECENT) > 5000:
        _RECENT.clear()


def _warmup() -> None:
    """Load the ONNX models at startup so the first scan isn't slow."""
    if visual.MODEL_PATH.exists():
        visual._get_session()
    if temporal.MODEL_PATH.exists():
        temporal._sess()


@app.on_event("startup")
async def _warm():
    await asyncio.to_thread(_warmup)


@app.post("/api/scan")
async def scan(request: Request, file: UploadFile, key: str = Form(""), platform: str = Form("web")):
    """
    Extension endpoint: a ~10 s clip recorded from the playing video. Runs the full website workflow
    (all models + agent debate) and returns one JSON verdict with the debate transcript.
    """
    key = key[:300]
    if key and key in SCAN_CACHE:
        return {**SCAN_CACHE[key], "cached": True}
    _guard(request)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    job = uuid.uuid4().hex[:12]
    raw = config.UPLOAD_DIR / f"scan-{job}{Path(file.filename or '').suffix.lower() or '.webm'}"
    mp4 = config.UPLOAD_DIR / f"scan-{job}.mp4"
    size, limit = 0, 40 * 1024 * 1024
    with raw.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                raw.unlink(missing_ok=True)
                raise HTTPException(413, "Clip too large")
            out.write(chunk)
    t0 = asyncio.get_running_loop().time()
    try:
        # MediaRecorder WebM has no index and variable timestamps; make a constant-rate MP4 the models can seek in.
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-an", "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "12", "-fps_mode", "cfr", "-r", "30", "-movflags", "+faststart", str(mp4))
        if await proc.wait() != 0 or not mp4.exists():
            raise HTTPException(400, "Could not decode the recorded clip")
        prep_ms = int((asyncio.get_running_loop().time() - t0) * 1000)
        # Same workflow as the website: every model, then the agent debate.
        events: list[dict] = []
        async with RUN_SLOTS:
            # The clip was recorded from a social-media stream, so its own bitrate hides how compressed the source was.
            result = await pipeline.run(mp4, events.append, debate=True, max_seconds=12, compressed_source=platform != "web")
        result["debate"] = [{"round": e["round"], "agent": e["agent"], "name": e["name"], "verdict": e.get("verdict"),
                             "confidence": e.get("confidence"), "argument": e.get("argument") or e.get("error", ""),
                             "evidence": [x["id"] for x in e.get("evidence", [])]}
                            for e in events if e["type"] == "agent_message"]
        result["early_stop"] = next((e["reason"] for e in events if e["type"] == "early_stop"), None)
        result = {k: v for k, v in result.items() if k != "type"}
        result["timings"]["prepare"] = prep_ms
        result["timings"]["total"] += prep_ms
        result["platform"] = platform[:20]
    finally:
        raw.unlink(missing_ok=True)
        mp4.unlink(missing_ok=True)
    if key and result["verdict"] in ("FAKE", "REAL"):
        if len(SCAN_CACHE) > 2000:
            SCAN_CACHE.clear()
        SCAN_CACHE[key] = result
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
        if RUN_SLOTS.locked():
            job.push({"type": "queued", "message": "Another video is being analysed; yours starts next."})
        async with RUN_SLOTS:
            await pipeline.run(path, job.push)
    except Exception as e:  # report failure to the browser instead of hanging
        log.exception("analysis failed")
        job.push({"type": "error", "message": f"Analysis failed: {e}"})
    finally:
        job.finished = True
        job.push({"type": "done"})
        path.unlink(missing_ok=True)  # don't keep user videos


@app.post("/api/analyze")
async def analyze(request: Request, file: UploadFile):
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
    try:
        _guard(request)  # cached replays are free; only new analyses count
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    if len(JOBS) >= 200:  # keep memory bounded on a long-running server: drop the oldest finished jobs
        for old in [k for k, j in JOBS.items() if j.finished][:50]:
            BY_SHA.pop(JOBS[old].sha, None)
            del JOBS[old]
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


# Production: serve the built website from the same origin (set STATIC_DIR, e.g. in the Docker image).
# Mounted last so every /api route above takes precedence.
if config.STATIC_DIR and Path(config.STATIC_DIR).is_dir():
    app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="site")
