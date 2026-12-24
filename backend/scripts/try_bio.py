"""Dev helper: run tracking + biology model on clips and print the evidence."""

import json
import sys
import time

from pulseproof.bio import analyse
from pulseproof.tracking import track_video

for f in sys.argv[1:]:
    s = time.time()
    tr = track_video(f)
    t1 = time.time()
    r = analyse(tr)
    t2 = time.time()
    print(f"{f}: track {t1 - s:.1f}s, bio {t2 - t1:.2f}s -> {r['verdict']} p_real={r['p_real']} hr={r.get('heart_rate_bpm')}")
    print("  ", r["summary"], "| quality:", json.dumps(r["quality"]))
    for k, v in r["features"].items():
        print(f"   {k:24s} {v['value']!s:>8}  contrib {v['contribution']:+.2f}")
    print("   HR series:", [(h["t"], h["bpm"], h["snr_db"]) for h in r["hr_series"]])
