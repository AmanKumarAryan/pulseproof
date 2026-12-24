"""Dev helper: upload a clip to the running API and print the event stream compactly."""

import json
import sys

import httpx

base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"
with open(sys.argv[1], "rb") as f:
    job = httpx.post(f"{base}/api/analyze", files={"file": (sys.argv[1].rsplit("/", 1)[-1], f)}, timeout=120).json()
print("job", job)
with httpx.stream("GET", f"{base}/api/jobs/{job['job_id']}/events", timeout=None) as r:
    for line in r.iter_lines():
        if not line.startswith("data: "):
            continue
        e = json.loads(line[6:])
        t = e["type"]
        if t == "report":
            d = e["data"]
            print(f"REPORT {e['kind']:10s} {e['ms']:>6} ms  {d.get('verdict', d.get('overall', ''))!s:13s} {str(d.get('summary', ''))[:120]}")
        elif t == "agent_message":
            print(f"  R{e['round']} {e['name']:9s} {e.get('verdict')!s:6s} {e.get('confidence')!s:>3}%  "
                  f"[{','.join(x['id'] for x in e.get('evidence', []))}] {(e.get('argument') or e.get('error', ''))[:220]}")
        elif t == "verdict":
            print("VERDICT", e["verdict"], e["score"], "| measurements", e["measurement"]["score"],
                  [(v["source"], v["verdict"], v["weight"]) for v in e["measurement"]["votes"]],
                  "| panel", e["panel"]["score"], "| total", e["timings"]["total"], "ms")
        elif t in ("early_stop", "error"):
            print(t.upper(), e.get("reason", e.get("message")))
