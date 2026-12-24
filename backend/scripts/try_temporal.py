"""Dev helper: temporal-straightness features for each clip."""

import sys
import time
from pathlib import Path

from pulseproof import temporal

for f in sys.argv[1:]:
    s = time.time()
    r = temporal.analyse(Path(f))
    print(f"{Path(f).name:34s} {time.time() - s:5.1f}s", r.get("features"))
