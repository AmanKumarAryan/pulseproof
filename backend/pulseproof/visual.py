"""
Visual AI-artifact model: Community Forensics ViT (Park & Owens, CVPR 2025), trained on
2.7M images from 4,803 generators. Runs locally on CPU via ONNX on sampled frames.
Weights: huggingface.co/buildborderless/CommunityForensics-DeepfakeDet-ViT (MIT).
"""

from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "community_forensics_vit.onnx"
MODEL_URL = "https://huggingface.co/buildborderless/CommunityForensics-DeepfakeDet-ViT/resolve/main/onnx/model.onnx"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)

_session = None
_lock = threading.Lock()


def _get_session():
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            _session = ort.InferenceSession(str(MODEL_PATH), opts, providers=["CPUExecutionProvider"])
    return _session


def _preprocess(rgb: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[:2]
    s = 440 / min(h, w)
    img = cv2.resize(rgb, (max(384, round(w * s)), max(384, round(h * s))), interpolation=cv2.INTER_CUBIC)
    H, W = img.shape[:2]
    top, left = (H - 384) // 2, (W - 384) // 2
    img = img[top:top + 384, left:left + 384].astype(np.float32) / 255.0
    return ((img - MEAN) / STD).transpose(2, 0, 1)


def sample_frames(path: Path, n: int = 8, max_seconds: float = 20.0) -> list[tuple[float, np.ndarray]]:
    """Evenly spaced frames in one sequential pass (seeking re-decodes from the previous keyframe each time)."""
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    last = min(total - 1 if total > 0 else int(max_seconds * fps), int(max_seconds * fps))
    want = set(np.linspace(0, max(last, 0), n).astype(int).tolist())
    out, idx = [], -1
    while idx < max(want):
        if not cap.grab():
            break
        idx += 1
        if idx in want:
            ok, bgr = cap.retrieve()
            if ok:
                out.append((idx / fps, cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
    cap.release()
    return out


def analyse(path: Path, max_seconds: float = 20.0, n_frames: int = 16) -> dict:
    base = {"model": "Community Forensics ViT (CVPR 2025, 4,803 generators), local ONNX"}
    if not MODEL_PATH.exists():
        return {**base, "available": False, "summary": f"Model file missing; download {MODEL_URL} to {MODEL_PATH}"}
    frames = sample_frames(path, n_frames, max_seconds)
    if not frames:
        return {**base, "available": False, "summary": "Could not read frames."}
    sess = _get_session()
    batch = np.stack([_preprocess(f) for _, f in frames]).astype(np.float32)
    logits = sess.run(None, {"pixel_values": batch})[0][:, 0]
    probs = 1 / (1 + np.exp(-logits))
    # Generated videos are often only flagged on some frames (motion blur and compression hide
    # artifacts elsewhere), so the score is the mean of the 3 most suspicious frames.
    top = float(np.sort(probs)[-3:].mean())
    n_high = int(np.sum(probs > 0.5))
    mean = float(probs.mean())
    # Starting thresholds from 4 dev clips; refit on the labelled set (scripts/evaluate.py).
    verdict = "likely_ai" if top >= 0.8 and mean >= 0.25 else "likely_real" if top <= 0.3 else "unclear"
    return {
        **base,
        "available": True,
        "verdict": verdict,
        "p_fake": round(top, 3),
        "p_fake_mean": round(mean, 3),
        "frames_flagged": f"{n_high}/{len(probs)}",
        "per_frame": [{"t": round(t, 1), "p_fake": round(float(p), 3)} for (t, _), p in zip(frames, probs)],
        "summary": f"AI-generated score {top:.0%} (top-3 frames; average {probs.mean():.0%}); {n_high} of {len(probs)} frames above 50%. "
                   "Image-level detector: strong on fully generated video, weak on face swaps pasted onto real footage.",
    }
