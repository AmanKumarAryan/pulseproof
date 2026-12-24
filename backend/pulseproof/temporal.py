"""
Temporal "straightness" features (after ReStraV, Interno et al., NeurIPS 2025).
Natural video traces a relatively straight path through a self-supervised vision model's
feature space; generated video bends more, frame to frame. We embed short clips with
DINOv2-small (ONNX, CPU) and measure step sizes and curvature of the trajectory.
"""

from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "dinov2_small.onnx"
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
CLIP_FRAMES = 24       # 24 frames over ~2 s, as in the paper
CLIP_SECONDS = 2.0

_session = None
_lock = threading.Lock()


def _sess():
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = 4
            _session = ort.InferenceSession(str(MODEL_PATH), o, providers=["CPUExecutionProvider"])
    return _session


def _prep(rgb: np.ndarray) -> np.ndarray:
    img = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    return ((img - MEAN) / STD).transpose(2, 0, 1)


def _clips(path: Path, n_clips: int, max_seconds: float) -> list[tuple[float, np.ndarray]]:
    """One sequential decode pass (seeking in H.264 is slow); keep only the frames we need."""
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = min(total / fps if total else max_seconds, max_seconds)
    starts = np.linspace(0, max(0.0, dur - CLIP_SECONDS), n_clips)
    want: dict[int, list[tuple[int, int]]] = {}
    for ci, st in enumerate(starts):
        for fi, t in enumerate(st + np.arange(CLIP_FRAMES) * (CLIP_SECONDS / CLIP_FRAMES)):
            want.setdefault(int(round(t * fps)), []).append((ci, fi))
    last = max(want) if want else -1
    buf = [[None] * CLIP_FRAMES for _ in starts]
    idx = -1
    while idx < last:
        if not cap.grab():
            break
        idx += 1
        if idx in want:
            ok, bgr = cap.retrieve()
            if ok:
                x = _prep(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
                for ci, fi in want[idx]:
                    buf[ci][fi] = x
    cap.release()
    return [(float(st), np.stack(c)) for st, c in zip(starts, buf) if all(f is not None for f in c)]


def trajectory_features(emb: np.ndarray) -> dict:
    """emb: (T, D). Step size and curvature (angle between successive steps) statistics."""
    d = np.diff(emb, axis=0)
    step = np.linalg.norm(d, axis=1)
    u = d / np.maximum(step[:, None], 1e-8)
    cos = np.clip((u[1:] * u[:-1]).sum(1), -1, 1)
    curv = np.degrees(np.arccos(cos))
    rel = step / (np.linalg.norm(emb, axis=1).mean() + 1e-8)
    return {"curv_mean": float(curv.mean()), "curv_std": float(curv.std()), "curv_max": float(curv.max()),
            "step_mean": float(rel.mean()), "step_cv": float(rel.std() / (rel.mean() + 1e-8))}


# Provisional thresholds on median curvature (degrees), set from 5 dev clips:
# real 93-97, AI 101-104. Refit on the labelled set.
REAL_MAX = 97.0
AI_MIN = 100.0


def analyse(path: Path, max_seconds: float = 30.0, n_clips: int = 6) -> dict:
    base = {"model": "Temporal straightness: DINOv2-small trajectories (after ReStraV, NeurIPS 2025), local ONNX",
            "provisional": True}
    if not MODEL_PATH.exists():
        return {**base, "available": False, "summary": "DINOv2 model file missing."}
    clips = _clips(path, n_clips, max_seconds)
    if not clips:
        return {**base, "available": False, "summary": "Could not read frames."}
    s = _sess()
    per = []
    for start, c in clips:
        out = s.run(None, {"pixel_values": c.astype(np.float32)})[0]
        per.append({"t": round(start, 1), **trajectory_features(out[:, 0, :])})  # CLS token per frame
    curv = float(np.median([p["curv_mean"] for p in per]))
    verdict = "likely_ai" if curv >= AI_MIN else "likely_real" if curv <= REAL_MAX else "unclear"
    n_bent = sum(p["curv_mean"] >= AI_MIN for p in per)
    return {
        **base,
        "available": True,
        "verdict": verdict,
        "curvature": round(curv, 1),
        "thresholds": {"real_max": REAL_MAX, "ai_min": AI_MIN},
        "clips": len(per),
        "clips_bent": f"{n_bent}/{len(per)}",
        "features": {k: round(float(np.median([p[k] for p in per])), 3) for k in per[0] if k != "t"},
        "per_clip": [{k: round(v, 2) for k, v in p.items()} for p in per],
        "votes": False,
        "summary": f"Frame-to-frame path through DINOv2 feature space bends {curv:.0f}\u00b0 on average; "
                   f"{n_bent} of {len(per)} 2-second clips above {AI_MIN:.0f}\u00b0. EXPERIMENTAL, NOT VOTING: low-motion, heavily "
                   "compressed real video (e.g. Instagram talking heads) also bends 105-108\u00b0, because compression noise "
                   "dominates small motion.",
    }
