from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, ip_network
from typing import Protocol

from pydantic import BaseModel, JsonValue

from .errors import UnifiError

type Payload = dict[str, JsonValue]


class Site(Protocol):
    def list_all(self, path: str) -> list[Payload]: ...
    def read(self, path: str) -> Payload: ...
    def write(self, method: str, path: str, body: Payload) -> None: ...


class Metadata(BaseModel):
    origin: str


class Zone(BaseModel):
    id: str
    name: str
    networkIds: list[str]
    metadata: Metadata


class Network(BaseModel):
    id: str
    name: str
    vlanId: int
    default: bool
    metadata: Metadata


class Range(BaseModel):
    start: IPv4Address
    end: IPv4Address


class Segment(BaseModel):
    vlan: int
    cidr: IPv4Network
    gateway: IPv4Address
    pool: Range
    domain: str

    def network(self, zone_id: str) -> Payload:
        if not (
            self.gateway in self.cidr
            and self.cidr.network_address
            < self.pool.start
            <= self.pool.end
            < self.cidr.broadcast_address
            and not self.pool.start <= self.gateway <= self.pool.end
            and 2 <= self.vlan <= 4009
        ):
            raise UnifiError("invalid agent network or DHCP pool")
        return {
            "name": NETWORK,
            "enabled": True,
            "management": "GATEWAY",
            "vlanId": self.vlan,
            "zoneId": zone_id,
            "internetAccessEnabled": True,
            "cellularBackupEnabled": False,
            "isolationEnabled": False,
            "mdnsForwardingEnabled": False,
            "ipv4Configuration": {
                "hostIpAddress": str(self.gateway),
                "prefixLength": self.cidr.prefixlen,
                "autoScaleEnabled": False,
                "dhcpConfiguration": {
                    "mode": "SERVER",
                    "ipAddressRange": {"start": str(self.pool.start), "stop": str(self.pool.end)},
                    "domainName": self.domain,
                    "leaseTimeSeconds": 86400,
                    "pingConflictDetectionEnabled": True,
                },
            },
        }


# The site API has no owner tags. Reserve exact names and require matching
# user-defined objects, VLAN and exclusive zone membership before updates.
ZONE = "Nix Agents"
NETWORK = "Nix Agents VLAN"


@dataclass(frozen=True)
class Change:
    method: str
    path: str
    body: Payload

    @property
    def phase(self) -> str:
        if self.path == "firewall/zones":
            return "zone"
        if self.path.startswith("networks"):
            return "network"
        if self.path.startswith("firewall/policies/ordering"):
            return "order"
        return "rules"


def zones(site: Site) -> dict[str, Zone]:
    result: dict[str, Zone] = {}
    for item in site.list_all("firewall/zones"):
        zone = Zone.model_validate(item)
        if (
            zone.name == "Agents"
            or zone.name in result
            or any(z.id == zone.id for z in result.values())
        ):
            raise UnifiError(f"ambiguous zone {zone.name}")
        result[zone.name] = zone
    for name in ("Internal", "External", "Gateway"):
        if name not in result or result[name].metadata.origin != "SYSTEM_DEFINED":
            raise UnifiError(f"missing system zone {name}")
    return result


def network_plan(site: Site, segment: Segment, zone: Zone | None) -> list[Change]:
    desired = segment.network(zone.id if zone else "<new zone>")
    owned: Network | None = None
    current: Payload = {}
    for item in site.list_all("networks"):
        network = Network.model_validate(item)
        details = site.read(f"networks/{network.id}")
        if details.get("id") != network.id:
            raise UnifiError("network detail does not match inventory")
        if network.name == NETWORK:
            if (
                owned
                or network.default
                or network.vlanId != segment.vlan
                or network.metadata.origin != "USER_DEFINED"
                or details.get("management") != "GATEWAY"
            ):
                raise UnifiError("ambiguous agent network ownership")
            owned, current = network, details
            continue
        if network.vlanId == segment.vlan:
            raise UnifiError("agent VLAN already in use")
        ipv4 = details.get("ipv4Configuration")
        if isinstance(ipv4, dict):
            subnet = ip_network(f"{ipv4['hostIpAddress']}/{ipv4['prefixLength']}", strict=False)
            additional = ipv4.get("additionalHostIpSubnets", [])
            if not isinstance(additional, list):
                raise UnifiError("invalid additional subnets")
            if subnet.overlaps(segment.cidr) or any(
                ip_network(str(value), strict=False).overlaps(segment.cidr) for value in additional
            ):
                raise UnifiError("agent subnet already in use")

    if zone is None:
        if owned:
            raise UnifiError("agent network exists without its zone")
        return [
            Change("POST", "firewall/zones", {"name": ZONE, "networkIds": []}),
            Change("POST", "networks", desired),
        ]
    if zone.metadata.origin != "USER_DEFINED" or zone.networkIds != ([owned.id] if owned else []):
        raise UnifiError("unexpected agent zone membership")
    if not owned:
        return [Change("POST", "networks", desired)]
    if current.get("zoneId") != zone.id:
        raise UnifiError("inconsistent agent zone binding")
    if current.get("ipv6Configuration") or any(current.get(k) != v for k, v in desired.items()):
        return [Change("PUT", f"networks/{owned.id}", desired)]
    return []
