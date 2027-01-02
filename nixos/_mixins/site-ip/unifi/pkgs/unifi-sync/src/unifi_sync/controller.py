import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from prometheus_client import CollectorRegistry, Gauge, write_to_textfile

from .client import UnifiLegacyClient
from .dns import policies_by_key, policy_key
from .errors import UnifiError
from .firewall import Policy, apply, plan
from .isolation import NETWORK, Payload, Site


def verify(site: Site, policy: Policy, clients: list[Payload], legacy: list[Payload]) -> set[str]:
    failures = {change.phase for change in plan(site, policy)}
    # Fixed leases reference networkconf IDs, distinct from integration network IDs.
    networks = [
        item
        for item in legacy
        if item.get("name") == NETWORK
        and str(item.get("vlan")) == str(policy.vlan)
        and item.get("ip_subnet") == f"{policy.gateway}/{policy.cidr.prefixlen}"
    ]
    matches = [
        item
        for item in clients
        if item.get("use_fixedip")
        and (item.get("fixed_ip") == str(policy.workstation) or item.get("mac") == policy.mac)
    ]
    if (
        len(networks) != 1
        or len(matches) != 1
        or matches[0].get("mac") != policy.mac
        or matches[0].get("fixed_ip") != str(policy.workstation)
        or matches[0].get("network_id") != networks[0]["_id"]
    ):
        failures.add("reservation")
    records = policies_by_key(site.list_all("dns/policies"))
    record = records.get(policy_key("A_RECORD", f"{policy.hostname}.{policy.domain}"))
    if (
        not record
        or not record.get("enabled")
        or record.get("ipv4Address") != str(policy.workstation)
    ):
        failures.add("dns")
    return failures


def publish(directory: Path, failures: set[str]) -> None:
    registry = CollectorRegistry()
    discrepancy = Gauge(
        "workstation_isolation_drift",
        "Isolation verification failure",
        ["category"],
        registry=registry,
    )
    for category in ("controller", "zone", "network", "rules", "order", "reservation", "dns"):
        discrepancy.labels(category).set(category in failures)
    Gauge("workstation_isolation_checked_seconds", "Last attempt", registry=registry).set(
        time.time()
    )
    write_to_textfile(str(directory / "isolation.prom"), registry)
    if not failures:
        success = CollectorRegistry()
        Gauge("workstation_isolation_success_seconds", "Last verified", registry=success).set(
            time.time()
        )
        write_to_textfile(str(directory / "verified.prom"), success)


@dataclass
class Controller:
    client: UnifiLegacyClient
    base: str

    @classmethod
    def connect(cls, policy: Policy) -> "Controller":
        client = UnifiLegacyClient(
            policy.baseUrl,
            os.environ.get("UNIFI_API_KEY") or Path("/run/secrets/unifiApiKey").read_text().strip(),
            policy.site,
            True,
            False,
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
    parser.add_argument("--metrics", type=Path)
    args = parser.parse_args()
    try:
        policy = Policy.model_validate_json(args.config.read_bytes())
        site = Controller.connect(policy)
        if args.action == "apply":
            apply(site, policy)
            return 0
        if args.action == "plan":
            pending = plan(site, policy)
            print(json.dumps([asdict(change) for change in pending], indent=2))
            return 0
        failures = verify(
            site, policy, site.client.list_known_clients(), site.client.list_networks()
        )
    except (UnifiError, OSError, ValueError, KeyError):
        # API errors can contain controller response bodies.
        failures = {"controller"}
    if args.metrics:
        publish(args.metrics, failures)
    if failures:
        print("Isolation check failed: " + ", ".join(sorted(failures)), file=sys.stderr)
        return 1
    print(json.dumps({"host": policy.hostname, "vlan": policy.vlan}))
    return 0
