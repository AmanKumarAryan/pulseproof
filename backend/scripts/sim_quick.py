"""Build the extension's /api/quick payload from a local clip (36 frames at 12 fps + 3 stills) and time the call."""

import base64
import json
import sys
import time

import cv2
import httpx


def grab(cap, fps, t, side, q):
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
    ok, bgr = cap.read()
    if not ok:
        return None
    h, w = bgr.shape[:2]
    s = min(1.0, side / max(h, w))
    if s < 1:
        bgr = cv2.resize(bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, q])[1]).decode()


path, start = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
text = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
cap = cv2.VideoCapture(path)
fps = cap.get(cv2.CAP_PROP_FPS)
seq = [f for f in (grab(cap, fps, start + k / 12, 448, 92) for k in range(36)) if f]
stills = [f for f in (grab(cap, fps, start + d, 720, 90) for d in (0.0, 1.5, 2.9)) if f]
payload = {"platform": "test", "sequence": seq, "stills": stills, "text": text}
if len(sys.argv) > 4:
    payload["prior_windows"] = json.loads(sys.argv[4])
body = json.dumps(payload)
t0 = time.time()
r = httpx.post("http://127.0.0.1:8000/api/quick", content=body, headers={"Content-Type": "application/json"}, timeout=60).json()
print(f"{path.rsplit('/', 1)[-1]:32s} @{start:4.1f}s {len(body) // 1024:5d} KB  {int((time.time() - t0) * 1000):5d} ms  -> {r.get('verdict'):6s} "
      f"p_ai {r.get('p_ai')}  curv {r.get('temporal', {}).get('curvature')} {r.get('temporal', {}).get('all_windows')}  "
      f"pix {r.get('visual', {}).get('p_fake')}  ctx {r.get('context', {}).get('p_ai')}  {r.get('timings')}")
