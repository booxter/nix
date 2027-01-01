"""Materialize a read-only arr-mcp configuration from systemd credentials."""

import hashlib
import json
import os
import re
import secrets
import sys
from pathlib import Path


def main() -> None:
    config_dir = Path(os.environ["ARR_MCP_CONFIG_DIR"])
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    config = json.loads(Path(sys.argv[1]).read_text())
    caller_hash = (credentials / "caller-hash").read_text().strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", caller_hash):
        raise ValueError("Caller credential must be a SHA-256 token hash")

    # Claim the management UI with an unretained random password. The proxy
    # never exposes it, and a local caller cannot claim it on first start.
    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(
        secrets.token_bytes(32), salt=salt, n=16384, r=8, p=1, dklen=64
    ).hex()
    config["auth"].update(
        username="disabled",
        password_hash=f"scrypt${salt.hex()}${password_hash}",
        tokens=[{"name": "media-reader", "tier": "read", "hash": caller_hash}],
    )
    for name, service in config["services"].items():
        service["api_key_file"] = str(credentials / f"{name}-key")
        if not Path(service["api_key_file"]).read_text().strip():
            raise ValueError(f"Empty credential for {name}")

    # JSON is valid YAML. Replace the complete generated state at every start
    # so any ad-hoc edits cannot widen a service or caller's permissions.
    temporary = config_dir / "config.yaml.new"
    temporary.write_text(json.dumps(config, indent=2))
    temporary.chmod(0o600)
    temporary.replace(config_dir / "config.yaml")


if __name__ == "__main__":
    main()
