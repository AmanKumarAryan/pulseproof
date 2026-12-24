"""Run the full pipeline (models + agent debate) on one video from the command line."""

import asyncio
import json
import sys
from pathlib import Path

from pulseproof import pipeline


def show(ev: dict) -> None:
    t = ev["type"]
    if t == "report":
        d = ev["data"]
        print(f"[{ev['ms']:>6} ms] {ev['kind'].upper():10s} {d.get('verdict', d.get('overall', ''))!s:12s} {d.get('summary', '')}")
    elif t == "agent_message":
        if ev.get("verdict"):
            cites = ",".join(e["id"] for e in ev["evidence"])
            print(f"   R{ev['round']} {ev['name']:10s} {ev['verdict']:6s} {ev['confidence']:3d}%  ({ev['ms']} ms, cites {cites}) {ev['argument']}")
            if ev["dropped_citations"]:
                print("      dropped citations:", ev["dropped_citations"])
        else:
            print(f"   R{ev['round']} {ev['name']:10s} ERROR {ev.get('error')}")
    elif t in ("round", "early_stop", "stage", "error"):
        print(f"-- {t}: {ev.get('round', ev.get('reason', ev.get('message', '')))}")
    elif t == "verdict":
        print("== VERDICT", json.dumps({k: ev[k] for k in ("verdict", "score", "confidence", "votes", "timings")}))


asyncio.run(pipeline.run(Path(sys.argv[1]), show))
