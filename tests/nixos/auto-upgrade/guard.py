"""Report the playback state controlled by the test."""

import os
from pathlib import Path

with Path("/run/guard-starts").open("a", encoding="utf-8") as starts:
    starts.write(os.environ.get("GUARD_VERSION", "activation") + "\n")

if not Path("/run/playback-idle").exists():
    raise SystemExit(os.EX_TEMPFAIL)
