import json
import time
from collections import defaultdict
from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network
from itertools import combinations
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from .errors import UnifiError
from .isolation import (
    Change,
    Metadata,
    Payload,
    Segment,
    Site,
    ZoneMembershipError,
    network_plan,
    zones,
)

POLICIES = "firewall/policies"
# After the SYN-ACK even the initiator's ACK is ESTABLISHED.
INITIATOR = ("NEW", "ESTABLISHED")
REPLY = ("ESTABLISHED",)
type Pair = tuple[str, str]


class Peer(BaseModel):
    zone: str
    address: IPv4Address | IPv4Network


class Flow(BaseModel):
    name: str
    source: Peer
    destination: Peer
    protocol: Literal["tcp", "udp"]
    ports: list[int]


class Dhcp(BaseModel):
    client: int
    server: int


class Policy(BaseModel):
    networks: list[Segment] = Field(min_length=1)
    allowNew: list[Flow]
    dhcp: Dhcp
    nonPublic: list[IPv4Network]

    def contains(self, address: IPv4Address) -> bool:
        return any(address in network.cidr for network in self.networks)


def endpoint(zone: str, addresses: list[str], ports: list[int], *, invert: bool = False) -> Payload:
    result: Payload = {"zoneId": zone}
    filters: Payload = {}
    if addresses:
        filters["type"] = "IP_ADDRESS"
        filters["ipAddressFilter"] = {
            "type": "IP_ADDRESSES",
            "matchOpposite": invert,
            "items": [
                {"type": "SUBNET" if "/" in value else "IP_ADDRESS", "value": value}
                for value in addresses
            ],
        }
    if ports:
        filters.setdefault("type", "PORT")
        filters["portFilter"] = {
            "type": "PORTS",
            "matchOpposite": False,
            "items": [{"type": "PORT_NUMBER", "value": port} for port in ports],
        }
    if filters:
        result["trafficFilter"] = filters
    return result


def rule(
    name: str,
    source: Payload,
    destination: Payload,
    *,
    protocol: str | None = None,
    states: tuple[str, ...] = (),
) -> Payload:
    scope: Payload = {"ipVersion": "IPV4" if states else "IPV4_AND_IPV6"}
    if protocol:
        scope["protocolFilter"] = {
            "type": "NAMED_PROTOCOL",
            "matchOpposite": False,
            "protocol": {"name": protocol.upper()},
        }
    result: Payload = {
        "name": name,
        "enabled": True,
        "loggingEnabled": False,
        "action": {"type": "BLOCK"},
        "source": source,
        "destination": destination,
        "ipProtocolScope": scope,
    }
    if states:
        result["action"] = {"type": "ALLOW", "allowReturnTraffic": False}
        result["connectionStateFilter"] = list(states)
    return result


def rules(policy: Policy, ids: dict[str, str]) -> dict[Pair, list[Payload]]:
    managed = {ids[network.zone]: network for network in policy.networks}
    result: dict[Pair, list[Payload]] = defaultdict(list)
    for flow in policy.allowNew:
        src, dst = ids[flow.source.zone], ids[flow.destination.zone]
        if src not in managed and dst not in managed:
            raise UnifiError(f"{flow.name} must involve a managed zone")
        result[src, dst].append(
            rule(
                flow.name,
                endpoint(src, [str(flow.source.address)], []),
                endpoint(dst, [str(flow.destination.address)], flow.ports),
                protocol=flow.protocol,
                states=INITIATOR,
            )
        )

    gateway = ids["Gateway"]
    external = ids["External"]
    if not policy.nonPublic:
        raise UnifiError("missing non-public ranges")
    for zone, network in managed.items():
        result[zone, gateway].append(
            rule(
                "dhcp",
                endpoint(zone, [], [policy.dhcp.client]),
                endpoint(gateway, [], [policy.dhcp.server]),
                protocol="udp",
                states=INITIATOR,
            )
        )
        if network.internet:
            result[zone, external].append(
                rule(
                    "internet",
                    endpoint(zone, list(map(str, network.internet)), []),
                    endpoint(external, list(map(str, policy.nonPublic)), [], invert=True),
                    states=INITIATOR,
                )
            )
    for src, dst in list(result):
        result[dst, src].append(
            rule(
                f"reply/{dst}/{src}",
                {"zoneId": dst},
                {"zoneId": src},
                states=REPLY,
            )
        )
    # A pair of managed zones shares one rule order and one final deny.
    for src in ids.values():
        for dst in ids.values():
            owner = managed.get(src) or managed.get(dst)
            if owner is None:
                continue
            group = result[src, dst]
            group.append(rule(f"deny/{src}/{dst}", {"zoneId": src}, {"zoneId": dst}))
            for body in group:
                body["name"] = f"{owner.prefix}{body['name']}"
    return dict(sorted(result.items()))


class Order(BaseModel):
    beforeSystemDefined: list[str]
    afterSystemDefined: list[str]


class Binding(BaseModel):
    zoneId: str


class Existing(BaseModel):
    id: str
    name: str
    metadata: Metadata
    source: Binding
    destination: Binding


def comparable_rule(rule: Payload) -> Payload:
    result = deepcopy(rule)
    states = result.get("connectionStateFilter")
    if isinstance(states, list):
        states.sort(key=str)

    # UniFi reorders members of address and port filters. Policy order still matters.
    for side in ("source", "destination"):
        peer = result.get(side)
        filters = peer.get("trafficFilter") if isinstance(peer, dict) else None
        if not isinstance(filters, dict):
            continue

        for name in ("ipAddressFilter", "portFilter"):
            match filters.get(name):
                case {"items": list() as items}:
                    items.sort(key=lambda item: json.dumps(item, sort_keys=True))
    return result


def firewall_plan(
    site: Site, desired: dict[Pair, list[Payload]], prefixes: tuple[str, ...], new_zones: set[str]
) -> list[Change]:
    actual: dict[str, Payload] = {}
    by_pair: dict[Pair, set[str]] = defaultdict(set)
    expected = {str(body["name"]): pair for pair, group in desired.items() for body in group}
    if len(expected) != sum(map(len, desired.values())):
        raise UnifiError("duplicate firewall policy name")
    for item in site.list_all(POLICIES):
        existing = Existing.model_validate(item)
        pair = existing.source.zoneId, existing.destination.zoneId
        if existing.metadata.origin == "USER_DEFINED":
            by_pair[pair].add(existing.id)
        if existing.name.startswith(prefixes):
            if (
                existing.name in actual
                or existing.metadata.origin != "USER_DEFINED"
                or expected.get(existing.name) != pair
            ):
                raise UnifiError("stale or ambiguous managed policy")
            actual[existing.name] = item

    changes: list[Change] = []
    for pair, group in desired.items():
        managed = []
        for body in group:
            current = actual.get(str(body["name"]))
            if current is None:
                changes.append(Change("POST", POLICIES, body))
                continue
            managed.append(str(current["id"]))
            comparable: Payload = {
                k: v
                for k, v in current.items()
                if k not in {"metadata", "index", "id", "reportFlowEnabled", "description"}
                and v is not None
            }
            if comparable_rule(comparable) != comparable_rule(body):
                changes.append(Change("PUT", f"{POLICIES}/{current['id']}", body))
        if new_zones.intersection(pair):
            continue
        query = urlencode({"sourceFirewallZoneId": pair[0], "destinationFirewallZoneId": pair[1]})
        path = f"{POLICIES}/ordering?{query}"
        order = Order.model_validate(site.read(path).get("orderedFirewallPolicyIds"))
        before, after = order.beforeSystemDefined, order.afterSystemDefined
        if set(before + after) != by_pair[pair] or len(before + after) != len(by_pair[pair]):
            raise UnifiError("incomplete firewall ordering")
        if set(before) - set(managed):
            raise UnifiError("administrator rule could shadow managed policy")
        if before != managed:
            changes.append(
                Change(
                    "PUT",
                    path,
                    {
                        "orderedFirewallPolicyIds": {
                            "beforeSystemDefined": list(managed),
                            "afterSystemDefined": [key for key in after if key not in managed],
                        }
                    },
                )
            )
    return changes


def plan(site: Site, policy: Policy) -> list[Change]:
    inventory = zones(site)
    ids = {name: zone.id for name, zone in inventory.items()}
    new_zones = set()
    network = []
    for left, right in combinations(policy.networks, 2):
        if left.prefix == right.prefix or left.vlan == right.vlan or left.cidr.overlaps(right.cidr):
            raise UnifiError(f"conflicting networks: {left.zone} and {right.zone}")
    for segment in policy.networks:
        zone = inventory.get(segment.zone)
        network.extend(network_plan(site, segment, zone))
        if zone is None:
            ids[segment.zone] = f"<new {segment.zone}>"
            new_zones.add(ids[segment.zone])
    prefixes = tuple(segment.prefix for segment in policy.networks)
    firewall = firewall_plan(site, rules(policy, ids), prefixes, new_zones)
    return (
        [change for change in network if change.path == "firewall/zones"]
        + firewall
        + [change for change in network if change.path != "firewall/zones"]
    )


def network_readback(site: Site, policy: Policy) -> list[Change]:
    # UniFi publishes network and zone membership separately. Allow up to
    # ten seconds for them to agree without replaying any writes.
    deadline = time.monotonic() + 10
    while True:
        try:
            return plan(site, policy)
        except ZoneMembershipError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


def apply(site: Site, policy: Policy, *, dry_run: bool = False) -> list[Change]:
    # Each phase requires fresh IDs and effective state from the previous one.
    pending = plan(site, policy)
    if dry_run:
        return pending

    applied = []
    phases = ("zone", "rules", "order", "network")
    for index, phase in enumerate(phases):
        changes = [change for change in pending if change.phase == phase]
        if not changes:
            continue
        for change in changes:
            site.write(change.method, change.path, change.body)
        applied.extend(changes)
        pending = network_readback(site, policy) if phase == "network" else plan(site, policy)
        if any(change.phase in phases[: index + 1] for change in pending):
            raise UnifiError("incomplete isolation readback after " + phase)
    if pending:
        raise UnifiError("agent isolation readback failed")
    return applied
