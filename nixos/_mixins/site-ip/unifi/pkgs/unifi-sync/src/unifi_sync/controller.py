import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from .client import UnifiLegacyClient
from .errors import UnifiError
from .firewall import Policy, apply, plan
from .isolation import Payload


@dataclass
class Controller:
    client: UnifiLegacyClient
    base: str

    @classmethod
    def connect(cls, policy: Policy) -> "Controller":
        client = UnifiLegacyClient(
            policy.baseUrl, os.environ.get("UNIFI_API_KEY", ""), policy.site, True, False
        )
        matches = [s for s in client.list_sites() if s.get("internalReference") == policy.site]
        if len(matches) != 1 or not matches[0].get("id"):
            raise UnifiError("missing or ambiguous controller site")
        return cls(client, "/integration/v1/sites/" + quote(matches[0]["id"], safe="") + "/")

    def list_all(self, path: str) -> list[Payload]:
        return self.client.list_paginated(self.base + path)

    def read(self, path: str) -> Payload:
        data = self.client.request_json("GET", self.base + path)
        if not isinstance(data, dict):
            raise UnifiError("invalid controller response")
        return data

    def write(self, method: str, path: str, body: Payload) -> None:
        self.client.request_json(method, self.base + path, body)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["plan", "apply", "verify"])
    parser.add_argument("--config", type=Path, default=Path("/etc/unifi-sync/isolation.json"))
    args = parser.parse_args()
    try:
        policy = Policy.model_validate_json(args.config.read_bytes())
        site = Controller.connect(policy)
        if args.action == "apply":
            apply(site, policy)
            return 0
        pending = plan(site, policy)
        if args.action == "plan":
            print(json.dumps([asdict(change) for change in pending], indent=2))
        elif pending:
            raise UnifiError("agent network or firewall differs from policy")
    except (UnifiError, OSError, ValueError, KeyError) as error:
        print(f"Isolation check failed: {error}", file=sys.stderr)
        return 1
    return 0
