"""Dev helper: run tracking + measured physics checks on clips."""

import sys

from pulseproof import physics
from pulseproof.tracking import track_video

for f in sys.argv[1:]:
    r = physics.analyse(track_video(f))
    print(f, "->", r["summary"])
    for c in r["checks"]:
        print(f"   [{c['status']:10s}] {c['label']:40s} {c['value']!s:>6}  {c['detail']}")
