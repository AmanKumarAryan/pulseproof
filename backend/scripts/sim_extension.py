"""
Simulate what the extension sends: 24 frames at 12 fps (2 s), downscaled to max side 320 and
JPEG-encoded, from several start points. Prints single-window DINOv2 curvature per window.
"""

import sys
from pathlib import Path

import cv2
import numpy as np

from pulseproof import temporal

import os
MAX_SIDE = int(os.environ.get("SIDE", "320"))
Q = int(os.environ.get("Q", "85"))


def window(cap, fps, start):
    out = []
    for k in range(24):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round((start + k / 12) * fps)))
        ok, bgr = cap.read()
        if not ok:
            return None
        h, w = bgr.shape[:2]
        s = MAX_SIDE / max(h, w)
        small = cv2.resize(bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        if Q < 100:
            ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, Q])
            small = cv2.imdecode(jpg, cv2.IMREAD_COLOR)
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        out.append(temporal._prep(rgb))
    return np.stack(out)


sess = temporal._sess()
for f in sys.argv[1:]:
    cap = cv2.VideoCapture(f)
    fps = cap.get(cv2.CAP_PROP_FPS)
    dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps
    vals = []
    for start in np.arange(0.5, max(0.6, min(dur, 30) - 2.2), 3.0):
        w = window(cap, fps, start)
        if w is None:
            break
        emb = sess.run(None, {"pixel_values": w.astype(np.float32)})[0][:, 0, :]
        vals.append(temporal.trajectory_features(emb)["curv_mean"])
    print(f"{Path(f).name:32s} windows {len(vals):2d}  median {np.median(vals):6.1f}  min {min(vals):6.1f}  max {max(vals):6.1f}  "
          f"first {vals[0]:6.1f}  all {' '.join(f'{v:.0f}' for v in vals)}")
