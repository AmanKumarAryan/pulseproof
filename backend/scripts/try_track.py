"""Dev helper: run face tracking on clips and print a summary."""

import sys
import time

import numpy as np

from pulseproof.tracking import track_video

for f in sys.argv[1:]:
    s = time.time()
    tr = track_video(f)
    print(f, f"took {time.time() - s:.1f}s", "frames", len(tr.t), "fps", tr.fps, "face%", round(tr.face.mean() * 100),
          "faceH", round(tr.face_height_px), "block", round(tr.blockiness, 2), "size", tr.width, tr.height)
    print("  blink mean", np.nanmean(tr.blink, 0), "bg valid", np.mean(~np.isnan(tr.bg_rgb[:, :, 0]), 0))
