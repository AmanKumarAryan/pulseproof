"""Run the full website pipeline (models + debate) on the labelled dev clips and print one line per clip."""

import asyncio
import sys
import warnings
from pathlib import Path

warnings.simplefilter("ignore")
from pulseproof import pipeline  # noqa: E402

D = Path(__file__).resolve().parents[3] / "pulseproof-data"
CLIPS = [  # (file, truth)
    ("tvdl-x-venturetwins-720p.mp4", "AI"), ("tvdl-x-gkarnkool-720p.mp4", "AI"), ("dev/nvidia_fake_sample.mp4", "AI"),
    ("dev/control_still_photo.mp4", "AI"), ("Video-35821.mp4", "AI"),
    ("Video-20491.mp4", "real"), ("Video-24949.mp4", "real"), ("dev/real_cc1.mp4", "real"), ("dev/real_cc2.mp4", "real"),
    ("dev/nvidia_real_sample.mp4", "real"),
]

pick = sys.argv[1:]
for name, truth in CLIPS:
    if pick and not any(p in name for p in pick):
        continue
    ev: list[dict] = []
    r = asyncio.run(pipeline.run(D / name, ev.append, debate=True))
    ok = (r["verdict"] == "FAKE") == (truth == "AI") if r["verdict"] != "INCONCLUSIVE" else None
    mark = {True: "OK  ", False: "WRONG", None: "--  "}[ok]
    votes = ", ".join(f"{v['source'].split()[0]} {v['verdict'][0]}{v['weight']}" for v in r["measurement"]["votes"])
    agents = ", ".join(f"{v['name'].split()[-1]} {v['verdict'] or 'err'}" for v in r["panel"]["votes"])
    print(f"{mark} {truth:4s} {r['verdict']:12s} {r['score']:+.2f} | {name[:30]:30s} | {votes} | {agents}", flush=True)
