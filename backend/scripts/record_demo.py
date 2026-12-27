"""Record full analysis event streams for the sample clips, for the static (no-server) demo mode."""

import json
import subprocess
import sys
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:7860"
D = Path(__file__).resolve().parents[3] / "pulseproof-data"
OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "demo"
SAMPLES = [
    ("dog", "tvdl-x-venturetwins-720p.mp4", "AI dog-walk clip from X", "AI"),
    ("handstand", "Video-35821.mp4", "Handstand reel, labelled AI on Instagram", "AI"),
    ("santa", "Video-20491.mp4", "Edited Instagram reel (12 cuts)", "Real"),
    ("filmedit", "Video-24949.mp4", "Film fan edit (17 cuts)", "Real"),
    ("interview", "dev/real_cc2.mp4", "Real interview", "Real"),
]
OUT.mkdir(parents=True, exist_ok=True)
index = []
for sid, name, title, truth in SAMPLES:
    src = D / name
    with src.open("rb") as f:
        job = httpx.post(f"{BASE}/api/analyze", files={"file": (src.name, f)}, timeout=300).json()
    events = []
    with httpx.stream("GET", f"{BASE}/api/jobs/{job['job_id']}/events", timeout=None) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    (OUT / f"{sid}.json").write_text(json.dumps(events, default=str))
    # Small playback copy (the analysis used the full file).
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-t", "30", "-vf", "scale=-2:'min(480,ih)'",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "30", "-an", "-movflags", "+faststart", str(OUT / f"{sid}.mp4")], check=True)
    v = next((e for e in events if e["type"] == "verdict"), {})
    index.append({"id": sid, "title": title, "truth": truth, "verdict": v.get("verdict")})
    print(sid, v.get("verdict"), len(events), "events", flush=True)
(OUT / "index.json").write_text(json.dumps(index, indent=1))
