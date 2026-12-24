"""Dev helper: run the visual AI-artifact model on clips."""

import sys
import time
from pathlib import Path

from pulseproof import visual

for f in sys.argv[1:]:
    s = time.time()
    r = visual.analyse(Path(f))
    print(f"{f}: {time.time() - s:.1f}s -> {r.get('verdict')} {r['summary']}")
    print("   ", [p["p_fake"] for p in r.get("per_frame", [])])
