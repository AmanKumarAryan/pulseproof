"""
Mimic the extension: cut a 10 s piece, optionally degrade it like a social platform (H.264 CRF),
encode as VP8 WebM at 8 Mbit/s like MediaRecorder, POST to /api/scan and print the verdict.
usage: sim_scan.py clip.mp4 [start=1] [platform_crf=0]
"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

src, start = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "1"
crf = int(sys.argv[3]) if len(sys.argv) > 3 else 0
with tempfile.TemporaryDirectory() as tmp:
    piece = Path(tmp) / "piece.mp4"
    args = ["-c:v", "libx264", "-crf", str(crf), "-preset", "veryfast"] if crf else ["-c:v", "libx264", "-crf", "12"]
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", start, "-t", "10", "-i", src, "-an", *args, str(piece)], check=True)
    webm = Path(tmp) / "rec.webm"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(piece), "-c:v", "libvpx", "-b:v", "8M", "-deadline", "realtime",
                    "-cpu-used", "8", str(webm)], check=True)
    t0 = time.time()
    with webm.open("rb") as f:
        r = httpx.post("http://127.0.0.1:8000/api/scan", files={"file": ("rec.webm", f, "video/webm")},
                       data={"platform": "test"}, timeout=240).json()
name = Path(src).name + (f" crf{crf}" if crf else "")
votes = ", ".join(f"{v['source']}:{v['verdict'][0]}{v['weight']}" for v in r["measurement"]["votes"])
print(f"{name:36s} {int((time.time() - t0) * 1000):6d} ms -> {r['verdict']:11s} score {r['score']:+.2f} | {votes}")
for m in r.get("debate", []):
    print(f"{'':38s}R{m['round']} {m['name']:9s} {m['verdict']!s:6s} {m['confidence']!s:>3}% {m['argument'][:150]}")
print(f"{'':36s} bio={r['models']['biology']} phys={r['models']['physics_suspicious']} gem={r['models']['reasoner']} pix={r['models']['visual']} | {r['timings']}")
