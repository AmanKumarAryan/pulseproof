"""Dev helper: artifact-detector score at N frames/s over the whole clip, full frame vs. tiled crops."""

import sys
from pathlib import Path

import cv2
import numpy as np

from pulseproof import visual

path, fps = Path(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
cap = cv2.VideoCapture(str(path))
src = cap.get(cv2.CAP_PROP_FPS)
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
sess = visual._get_session()


def score(imgs):
    batch = np.stack([visual._preprocess(i) for i in imgs]).astype(np.float32)
    return 1 / (1 + np.exp(-sess.run(None, {"pixel_values": batch})[0][:, 0]))


for idx in np.arange(0, total, src / fps).astype(int):
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
    ok, bgr = cap.read()
    if not ok:
        break
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    # Full frame (centre crop) + three square tiles top/middle/bottom, so a tall reel is fully covered.
    s = min(h, w)
    tiles = [rgb[int(y):int(y) + s] for y in np.linspace(0, h - s, 3)] if h > w else [rgb[:, int(x):int(x) + s] for x in np.linspace(0, w - s, 3)]
    p = score([rgb] + tiles)
    print(f"{idx / src:5.1f}s full {p[0]:.2f}  tiles {' '.join(f'{x:.2f}' for x in p[1:])}  max {p.max():.2f}")
