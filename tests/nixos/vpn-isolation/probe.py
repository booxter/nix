"""Execute a test request inside a real vpnConfinement service."""

import json
import subprocess
from pathlib import Path


def main() -> None:
    directory = Path("/run/vpn-test")
    command = json.loads((directory / "request.json").read_text())
    result = subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    (directory / "result.json").write_text(
        json.dumps({"status": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
    )


if __name__ == "__main__":
    main()
