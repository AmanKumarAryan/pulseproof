"""Runs one analysis and emits progress events. Models run in parallel; the debate starts when all reports are in."""

from __future__ import annotations

import asyncio
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from . import agents, bio, config, physics, provenance, reasoner, visual
from .tracking import track_video


def _clean(obj):
    """Drop private keys (leading underscore) before sending to the browser."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


async def run(video_path: Path, emit: Callable[[dict], None]) -> dict:
    t0 = time.monotonic()
    timings: dict[str, int] = {}

    def done(stage: str, start: float):
        timings[stage] = int((time.monotonic() - start) * 1000)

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
            tr = await asyncio.to_thread(track_video, video_path, config.MAX_SECONDS)
            done("tracking", s)
            s2 = time.monotonic()
            b = await asyncio.to_thread(bio.analyse, tr)
            done("biology", s2)
            emit({"type": "report", "kind": "biology", "data": _clean(b), "ms": timings["tracking"] + timings["biology"]})
            s3 = time.monotonic()
            p = await asyncio.to_thread(physics.analyse, tr)
            done("physics", s3)
            emit({"type": "report", "kind": "physics", "data": p, "ms": timings["physics"]})
            return b, p

        async def visual_task():
            s = time.monotonic()
            emit({"type": "stage", "stage": "visual", "message": "Pixel-artifact detector is scanning frames"})
            v = await asyncio.to_thread(visual.analyse, video_path, config.MAX_SECONDS)
            done("visual", s)
            emit({"type": "report", "kind": "visual", "data": v, "ms": timings["visual"]})
            return v

        async def reasoner_task():
            s = time.monotonic()
            emit({"type": "stage", "stage": "reasoner", "message": "Video reasoner is watching the clip"})
            await asyncio.to_thread(reasoner.make_review_copy, video_path, review, config.MAX_SECONDS)
            r = await reasoner.analyse(review)
            done("reasoner", s)
            emit({"type": "report", "kind": "reasoner", "data": r, "ms": timings["reasoner"]})
            return r

        emit({"type": "stage", "stage": "models", "message": "Running all models in parallel"})
        prov, (b, p), r, v = await asyncio.gather(provenance_task(), local_models_task(), reasoner_task(), visual_task())

        s = time.monotonic()
        emit({"type": "stage", "stage": "debate", "message": "Agents are debating"})
        video_bytes = review.read_bytes() if review.exists() else None
        result = await agents.debate(b, p, r, prov, v, video_bytes, emit)
        done("debate", s)

    timings["total"] = int((time.monotonic() - t0) * 1000)
    final = {"type": "verdict", **result, "timings": timings,
             "models": {"biology": b.get("verdict"), "physics_suspicious": p.get("suspicious"),
                        "reasoner": r.get("overall"), "visual": v.get("verdict"),
                        "provenance_ai_marker": prov.get("ai_marker")}}
    emit(final)
    return final
