"""
One streaming pass over a video. Collects everything the biology and physics
models need as small arrays; frames themselves are not kept (except a few key frames).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import FaceLandmarker, FaceLandmarkerOptions, RunningMode

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"
MAX_SIDE = 640
TARGET_FPS = 30.0

# Skin patches centred on Face Mesh landmarks: forehead (8), cheeks (6 + 6), nose (2), chin (2).
PATCHES: dict[str, list[int]] = {
    "forehead": [151, 9, 108, 337, 67, 297, 69, 299],
    "left_cheek": [50, 101, 118, 205, 187, 123],
    "right_cheek": [280, 330, 347, 425, 411, 352],
    "nose": [195, 5],
    "chin": [199, 175],
}
PATCH_IDS: list[int] = [i for ids in PATCHES.values() for i in ids]
PATCH_REGION: list[str] = [r for r, ids in PATCHES.items() for _ in ids]
N_BG = 4
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152,
             148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
BLINK_KEYS = ("eyeBlinkLeft", "eyeBlinkRight")


@dataclass
class Track:
    fps: float
    t: np.ndarray                 # (n,) seconds
    face: np.ndarray              # (n,) bool, face found
    landmarks: np.ndarray         # (n, 478, 3) normalised; NaN when no face
    pose: np.ndarray              # (n, 4, 4) facial transformation matrix; NaN when no face
    blink: np.ndarray             # (n, 2) left/right blink blendshape score
    skin_rgb: np.ndarray          # (n, P, 3) mean RGB of each skin patch
    bg_rgb: np.ndarray            # (n, 4, 3) mean RGB of background patches (NaN if unavailable)
    face_luma: np.ndarray         # (n,)
    bg_luma: np.ndarray           # (n,)
    flow_face: np.ndarray         # (n, 2) mean optical flow inside the face oval (px/frame at flow scale)
    flow_ring: np.ndarray         # (n, 2) mean optical flow in a ring just outside the face oval
    scene_diff: np.ndarray        # (n,) mean abs grey-level change vs previous frame (160-px thumbnail); NaN for frame 0
    face_height_px: float         # in source-video pixels
    blockiness: float             # >1 means visible 8x8 compression blocks
    width: int
    height: int
    duration: float
    bpp: float = float("nan")     # encoded bits per pixel per frame of the source (low = heavily compressed)
    keyframes: list[np.ndarray] = field(default_factory=list)   # RGB images
    keyframe_times: list[float] = field(default_factory=list)
    map_frame: np.ndarray | None = None                          # RGB frame for the pulse map
    map_points: np.ndarray | None = None                         # (P, 2) patch centres in map_frame px




def _landmarker() -> FaceLandmarker:
    # FaceLandmarker in VIDEO mode keeps tracking state, so one per thread and per video.
    opts = FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
        running_mode=RunningMode.VIDEO,
        num_faces=1,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )
    return FaceLandmarker.create_from_options(opts)


def _box_mean(img: np.ndarray, cx: float, cy: float, half: float) -> np.ndarray:
    h, w = img.shape[:2]
    x0, x1 = int(max(0, cx - half)), int(min(w, cx + half + 1))
    y0, y1 = int(max(0, cy - half)), int(min(h, cy + half + 1))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return np.full(3, np.nan)
    return img[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)


def _blockiness(gray: np.ndarray) -> float:
    """Ratio of luminance jumps on the 8-px grid to jumps elsewhere. ~1 clean, >1.3 blocky."""
    g = gray.astype(np.float32)
    dx = np.abs(np.diff(g, axis=1))
    cols = np.arange(dx.shape[1])
    on = dx[:, cols % 8 == 7].mean()
    off = dx[:, cols % 8 != 7].mean()
    return float(on / off) if off > 0 else 1.0


def track_video(path: str | Path, max_seconds: float = 20.0, n_keyframes: int = 6) -> Track:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("Could not open video")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if not (1 <= src_fps <= 240):
        src_fps = 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(src_fps / TARGET_FPS)))
    fps = src_fps / step
    max_frames = int(max_seconds * src_fps)
    n_expected = min(total if total > 0 else max_frames, max_frames)
    key_at = set(np.linspace(0, max(n_expected - 1, 0), n_keyframes).astype(int) // step * step)
    map_at = (n_expected // 2) // step * step

    lmk = _landmarker()
    P = len(PATCH_IDS)
    rows: dict[str, list] = {k: [] for k in ("t", "face", "lm", "pose", "blink", "skin", "bg", "fl", "bl", "ff", "fr", "sd")}
    kbps = cap.get(cv2.CAP_PROP_BITRATE) or 0.0
    src_w, src_h = cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0, cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0
    bpp = kbps * 1000 / (src_w * src_h * src_fps) if kbps > 0 and src_w and src_h else float("nan")
    face_heights: list[float] = []
    blocks: list[float] = []
    keyframes: list[np.ndarray] = []
    key_times: list[float] = []
    map_frame = map_points = None
    prev_small = None
    W = H = 0
    idx = -1
    try:
        while idx + 1 < max_frames:
            ok, bgr = cap.read()
            idx += 1
            if not ok:
                break
            if idx % step:
                continue
            # Landmarks run on a downscaled copy (fast); skin colour is read at full resolution,
            # because faces are often small and every pixel averages out sensor noise.
            full = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            h0, w0 = bgr.shape[:2]
            scale = min(1.0, MAX_SIDE / max(h0, w0))
            if scale < 1:
                bgr = cv2.resize(bgr, (int(w0 * scale), int(h0 * scale)), interpolation=cv2.INTER_AREA)
            H, W = bgr.shape[:2]
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            t = idx / src_fps
            res = lmk.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), int(t * 1000))

            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (160, max(1, int(160 * H / W))), interpolation=cv2.INTER_AREA)
            flow = None
            sd = np.nan
            if prev_small is not None and prev_small.shape == small.shape:
                flow = cv2.calcOpticalFlowFarneback(prev_small, small, None, 0.5, 2, 9, 2, 5, 1.1, 0)
                sd = float(cv2.absdiff(prev_small, small).mean())
            prev_small = small

            rows["t"].append(t)
            rows["sd"].append(sd)
            if res.face_landmarks:
                lm = np.array([[p.x, p.y, p.z] for p in res.face_landmarks[0]], np.float32)
                px = lm[:, :2] * [W, H]
                pxf = lm[:, :2] * [w0, h0]
                face_h = float(np.linalg.norm(px[10] - px[152]))
                face_hf = float(np.linalg.norm(pxf[10] - pxf[152]))
                face_heights.append(face_hf)
                skin = np.stack([_box_mean(full, *pxf[i], max(2.0, 0.035 * face_hf)) for i in PATCH_IDS])
                x0, y0 = px[FACE_OVAL].min(axis=0)
                x1, y1 = px[FACE_OVAL].max(axis=0)
                fw, cy = x1 - x0, (y0 + y1) / 2
                bh = max(3.0, 0.08 * face_h)
                bg_centres = [(x0 - 0.7 * fw, cy), (x1 + 0.7 * fw, cy), (0.06 * W, 0.08 * H), (0.94 * W, 0.08 * H)]
                bg = []
                for cx, cy_ in bg_centres:
                    inside_face = x0 - bh < cx < x1 + bh and y0 - bh < cy_ < y1 + bh
                    in_frame = bh <= cx < W - bh and bh <= cy_ < H - bh
                    bg.append(_box_mean(rgb, cx, cy_, bh) if in_frame and not inside_face else np.full(3, np.nan))
                bg = np.stack(bg)
                # Face-oval and ring masks at flow scale.
                if flow is not None:
                    s = small.shape[1] / W
                    oval = (px[FACE_OVAL] * s).astype(np.int32)
                    m_face = np.zeros(small.shape, np.uint8)
                    cv2.fillConvexPoly(m_face, cv2.convexHull(oval), 1)
                    ring = cv2.dilate(m_face, np.ones((9, 9), np.uint8)) - m_face
                    ff = flow[m_face > 0].mean(axis=0) if m_face.any() else np.full(2, np.nan)
                    fr = flow[ring > 0].mean(axis=0) if ring.any() else np.full(2, np.nan)
                else:
                    ff = fr = np.full(2, np.nan)
                bs = {c.category_name: c.score for c in res.face_blendshapes[0]} if res.face_blendshapes else {}
                rows["face"].append(True)
                rows["lm"].append(lm)
                rows["pose"].append(np.array(res.facial_transformation_matrixes[0], np.float32)
                                    if res.facial_transformation_matrixes else np.full((4, 4), np.nan, np.float32))
                rows["blink"].append([bs.get(k, np.nan) for k in BLINK_KEYS])
                rows["skin"].append(skin)
                rows["bg"].append(bg)
                rows["fl"].append(float(np.nanmean(skin @ [0.299, 0.587, 0.114])))
                valid_bg = bg[~np.isnan(bg[:, 0])]
                rows["bl"].append(float((valid_bg @ [0.299, 0.587, 0.114]).mean()) if len(valid_bg) else np.nan)
                rows["ff"].append(ff)
                rows["fr"].append(fr)
                if len(blocks) < 30 and len(rows["t"]) % 10 == 1:
                    fy0, fy1 = int(max(0, y0)), int(min(H, y1))
                    fx0, fx1 = int(max(0, x0)), int(min(W, x1))
                    if fy1 - fy0 > 16 and fx1 - fx0 > 16:
                        blocks.append(_blockiness(gray[fy0:fy1, fx0:fx1]))
                if idx == map_at or (map_frame is None and idx > map_at):
                    map_frame, map_points = rgb.copy(), px[PATCH_IDS].copy()
            else:
                rows["face"].append(False)
                rows["lm"].append(np.full((478, 3), np.nan, np.float32))
                rows["pose"].append(np.full((4, 4), np.nan, np.float32))
                rows["blink"].append([np.nan, np.nan])
                rows["skin"].append(np.full((P, 3), np.nan))
                rows["bg"].append(np.full((N_BG, 3), np.nan))
                rows["fl"].append(np.nan)
                rows["bl"].append(np.nan)
                rows["ff"].append(np.full(2, np.nan))
                rows["fr"].append(np.full(2, np.nan))
            if idx in key_at:
                keyframes.append(rgb.copy())
                key_times.append(t)
    finally:
        lmk.close()
        cap.release()

    if not rows["t"]:
        raise ValueError("Video has no readable frames")
    t_arr = np.array(rows["t"])
    return Track(
        fps=fps,
        t=t_arr,
        face=np.array(rows["face"]),
        landmarks=np.stack(rows["lm"]),
        pose=np.stack(rows["pose"]),
        blink=np.array(rows["blink"], float),
        skin_rgb=np.stack(rows["skin"]),
        bg_rgb=np.stack(rows["bg"]),
        face_luma=np.array(rows["fl"], float),
        bg_luma=np.array(rows["bl"], float),
        flow_face=np.array(rows["ff"], float),
        flow_ring=np.array(rows["fr"], float),
        scene_diff=np.array(rows["sd"], float),
        face_height_px=float(np.median(face_heights)) if face_heights else 0.0,
        bpp=float(bpp),
        blockiness=float(np.median(blocks)) if blocks else 1.0,
        width=W,
        height=H,
        duration=float(t_arr[-1] - t_arr[0]) if len(t_arr) > 1 else 0.0,
        keyframes=keyframes,
        keyframe_times=key_times,
        map_frame=map_frame,
        map_points=map_points,
    )
