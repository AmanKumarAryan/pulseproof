"""
Runs one analysis and emits progress events. Models run in parallel.

- Full mode (website): all models, then the agent debate.
- Fast mode (extension): all models on a short clip, no debate, hard time budget. A model that
  doesn't finish in time is skipped and reported as such; the verdict uses what finished.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from . import agents, bio, config, decide, edits, physics, provenance, reasoner, temporal, visual
from .tracking import track_video

log = logging.getLogger("pulseproof")


def _clean(obj):
    """Drop private keys (leading underscore) before sending to the browser."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


def _skipped(model: str, why: str) -> dict:
    return {"model": model, "available": False, "skipped": True, "summary": why}


async def run(video_path: Path, emit: Callable[[dict], None], *, debate: bool = True,
              budget_s: float | None = None, max_seconds: float | None = None, fast: bool = False,
              compressed_source: bool = False) -> dict:
    t0 = time.monotonic()
    deadline = t0 + budget_s if budget_s else None
    max_s = max_seconds or config.MAX_SECONDS
    timings: dict[str, int] = {}

    def done(stage: str, start: float):
        timings[stage] = int((time.monotonic() - start) * 1000)

    def left() -> float | None:
        return None if deadline is None else max(0.1, deadline - time.monotonic())

    async def bounded(kind: str, coro, fallback: dict):
        try:
            return await asyncio.wait_for(coro, timeout=left())
        except asyncio.TimeoutError:
            emit({"type": "report", "kind": kind, "data": fallback, "ms": int((time.monotonic() - t0) * 1000)})
            return fallback
        except Exception as e:  # one model failing (network, bad input) must not take down the whole analysis
            log.exception("%s failed", kind)
            if fallback is None:
                return None
            fb = {**fallback, "summary": f"{kind} failed: {type(e).__name__}: {str(e)[:160]}"}
            emit({"type": "report", "kind": kind, "data": fb, "ms": int((time.monotonic() - t0) * 1000)})
            return fb

    with tempfile.TemporaryDirectory(prefix="pulseproof-") as tmp:
        review = Path(tmp) / "review.mp4"

        async def provenance_task():
            s = time.monotonic()
            r = await asyncio.to_thread(provenance.analyse, video_path)
            done("provenance", s)
            emit({"type": "report", "kind": "provenance", "data": r, "ms": timings["provenance"]})
            return r

        async def local_models_task():
            s = time.monotonic()
            emit({"type": "stage", "stage": "tracking", "message": "Tracking 478 face points per frame"})
            tr = await asyncio.to_thread(track_video, video_path, max_s)
            done("tracking", s)
            s2 = time.monotonic()
            ed = edits.detect(tr)
            b = await asyncio.to_thread(bio.analyse, tr, ed, compressed_source)
            done("biology", s2)
            emit({"type": "report", "kind": "biology", "data": _clean(b), "ms": timings["tracking"] + timings["biology"]})
            s3 = time.monotonic()
            p = await asyncio.to_thread(physics.analyse, tr, ed)
            p["edits"] = edits.public(ed)
            if ed["edited"]:
                p["summary"] += " " + ed["summary"]
            done("physics", s3)
            emit({"type": "report", "kind": "physics", "data": p, "ms": timings["physics"]})
            return b, p

        async def visual_task():
            s = time.monotonic()
            v = await asyncio.to_thread(visual.analyse, video_path, max_s, 8 if fast else 16)
            done("visual", s)
            emit({"type": "report", "kind": "visual", "data": v, "ms": timings["visual"]})
            return v

        async def temporal_task():
            s = time.monotonic()
            t = await asyncio.to_thread(temporal.analyse, video_path, max_s, 3 if fast else 6)
            done("temporal", s)
            emit({"type": "report", "kind": "temporal", "data": t, "ms": timings["temporal"]})
            return t

        async def reasoner_task():
            s = time.monotonic()
            await asyncio.to_thread(reasoner.make_review_copy, video_path, review, max_s)
            r = await reasoner.analyse(review, fast=fast)
            done("reasoner", s)
            emit({"type": "report", "kind": "reasoner", "data": r, "ms": timings["reasoner"]})
            return r

        emit({"type": "stage", "stage": "models", "message": "Running all models in parallel"})
        over = "Skipped: didn't finish within the time budget."
        async def no_temporal():
            # Fast mode: the motion-path model doesn't vote yet, so don't spend CPU on it.
            return _skipped("Temporal straightness", "Not run in fast mode (experimental, not voting).")

        prov, bp, r, v, tm = await asyncio.gather(
            bounded("provenance", provenance_task(), _skipped("Provenance", over)),
            bounded("biology", local_models_task(), None),
            bounded("reasoner", reasoner_task(), _skipped("Gemini video reasoner", over)),
            bounded("visual", visual_task(), _skipped("Pixel-artifact detector", over)),
            bounded("temporal", no_temporal() if fast else temporal_task(), _skipped("Temporal straightness", over)),
        )
        if bp is None:
            b = {"model": "PulseProof Bio", "verdict": "inconclusive", "quality": {"ok": False, "reasons": [over]}, "summary": over,
                 "features": {}}
            p = {"model": "PulseProof Physics", "checks": [], "suspicious": 0, "usable": 0, "summary": over}
            emit({"type": "report", "kind": "physics", "data": p, "ms": int((time.monotonic() - t0) * 1000)})
        else:
            b, p = bp

        mvotes = decide.measurement_votes(b, p, r, prov, v, tm)
        emit({"type": "measurement_vote", "votes": mvotes, "score": round(decide.score(mvotes), 3)})
        if debate:
            s = time.monotonic()
            emit({"type": "stage", "stage": "debate", "message": "Agents are debating"})
            video_bytes = review.read_bytes() if review.exists() else None
            panel = await agents.debate(b, p, r, prov, v, tm, video_bytes, emit, mvotes)
            result = {**decide.combine(mvotes, panel), "rounds": panel.get("rounds", 0)}
            done("debate", s)
        else:
            result = {**decide.standalone(mvotes), "rounds": 0}

    timings["total"] = int((time.monotonic() - t0) * 1000)
    final = {"type": "verdict", **result, "timings": timings,
             "models": {"biology": b.get("verdict"), "physics_suspicious": p.get("suspicious"),
                        "reasoner": r.get("overall"), "visual": v.get("verdict"), "temporal": tm.get("verdict"),
                        "provenance_ai_marker": prov.get("ai_marker")},
             "summaries": {"biology": b.get("summary"), "physics": p.get("summary"), "reasoner": r.get("summary"),
                           "visual": v.get("summary"), "temporal": tm.get("summary"), "provenance": prov.get("summary")},
             "reasoner_violations": (r.get("violations") or [])[:5]}
    emit(final)
    return final
