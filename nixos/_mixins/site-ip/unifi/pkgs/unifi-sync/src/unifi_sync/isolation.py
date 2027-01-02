from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, ip_network
from typing import Protocol

from pydantic import BaseModel, Field, JsonValue

from .errors import UnifiError

type Payload = dict[str, JsonValue]


class Site(Protocol):
    def list_all(self, path: str) -> list[Payload]: ...
    def read(self, path: str) -> Payload: ...
    def write(self, method: str, path: str, body: Payload) -> None: ...


class ZoneMembershipError(UnifiError):
    pass


class Metadata(BaseModel):
    origin: str


class Zone(BaseModel):
    id: str
    name: str
    networkIds: list[str]
    metadata: Metadata

    def verify_membership(self, network_id: str | None) -> None:
        if self.metadata.origin != "USER_DEFINED":
            raise UnifiError(f"unexpected zone owner for {self.name}")
        if self.networkIds != ([network_id] if network_id else []):
            raise ZoneMembershipError(f"unexpected zone membership for {self.name}")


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
    # UniFi has no owner tags. Reserve a zone and VLAN name per managed network.
    zone: str = Field(pattern=r"^Nix [A-Za-z0-9-]+$")
    internet: list[IPv4Address] = Field(default_factory=list)
    vlan: int
    cidr: IPv4Network
    gateway: IPv4Address
    pool: Range
    domain: str

    @property
    def name(self) -> str:
        return f"{self.zone} VLAN"

    @property
    def prefix(self) -> str:
        return self.zone.lower().replace(" ", "-") + "/"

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
            raise UnifiError(f"invalid network or DHCP pool for {self.zone}")
        if any(address not in self.cidr for address in self.internet):
            raise UnifiError(f"internet source outside {self.zone}")
        return {
            "name": self.name,
            "enabled": True,
            "management": "GATEWAY",
            "vlanId": self.vlan,
            "zoneId": zone_id,
            "internetAccessEnabled": bool(self.internet),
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
        if zone.name in result or any(z.id == zone.id for z in result.values()):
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
        if network.name == segment.name:
            if (
                owned
                or network.default
                or network.vlanId != segment.vlan
                or network.metadata.origin != "USER_DEFINED"
                or details.get("management") != "GATEWAY"
            ):
                raise UnifiError(f"ambiguous ownership of {segment.name}")
            owned, current = network, details
            continue
        if network.vlanId == segment.vlan:
            raise UnifiError(f"VLAN {segment.vlan} already in use")
        ipv4 = details.get("ipv4Configuration")
        if isinstance(ipv4, dict):
            subnet = ip_network(f"{ipv4['hostIpAddress']}/{ipv4['prefixLength']}", strict=False)
            additional = ipv4.get("additionalHostIpSubnets", [])
            if not isinstance(additional, list):
                raise UnifiError("invalid additional subnets")
            if subnet.overlaps(segment.cidr) or any(
                ip_network(str(value), strict=False).overlaps(segment.cidr) for value in additional
            ):
                raise UnifiError(f"subnet {segment.cidr} already in use")

    if zone is None:
        if owned:
            raise UnifiError(f"{segment.name} exists without its zone")
        return [
            Change("POST", "firewall/zones", {"name": segment.zone, "networkIds": []}),
            Change("POST", "networks", desired),
        ]
    zone.verify_membership(owned.id if owned else None)
    if not owned:
        return [Change("POST", "networks", desired)]
    if current.get("zoneId") != zone.id:
        raise UnifiError(f"inconsistent zone binding for {segment.name}")
    if current.get("ipv6Configuration") or any(current.get(k) != v for k, v in desired.items()):
        return [Change("PUT", f"networks/{owned.id}", desired)]
    return []
