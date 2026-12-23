"""Hold maintenance until the test releases playback."""

import os
import time
from pathlib import Path

with Path("/run/guard-starts").open("a", encoding="utf-8") as starts:
    starts.write(os.environ.get("GUARD_VERSION", "activation") + "\n")

while not Path("/run/playback-idle").exists():
    time.sleep(0.1)
