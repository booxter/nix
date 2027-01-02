from collections import defaultdict
from ipaddress import IPv4Address, IPv4Network
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel

from .errors import UnifiError
from .isolation import ZONE, Change, Metadata, Payload, Segment, Site, Zone, network_plan, zones

PREFIX = "nix-agents/"
POLICIES = "firewall/policies"
type Pair = tuple[str, str]


class Peer(BaseModel):
    zone: Literal["Agents", "Internal", "Gateway"]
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


class Policy(Segment):
    allowNew: list[Flow]
    dhcp: Dhcp
    nonPublic: list[IPv4Network]
    zoltar: IPv4Address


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
    state: str | None = None,
) -> Payload:
    scope: Payload = {"ipVersion": "IPV4" if state else "IPV4_AND_IPV6"}
    if protocol:
        scope["protocolFilter"] = {
            "type": "NAMED_PROTOCOL",
            "matchOpposite": False,
            "protocol": {"name": protocol.upper()},
        }
    result: Payload = {
        "name": PREFIX + name,
        "enabled": True,
        "loggingEnabled": False,
        "action": {"type": "BLOCK"},
        "source": source,
        "destination": destination,
        "ipProtocolScope": scope,
    }
    if state:
        result["action"] = {"type": "ALLOW", "allowReturnTraffic": False}
        result["connectionStateFilter"] = [state]
    return result


def rules(policy: Policy, inventory: dict[str, Zone], agent: str) -> dict[Pair, list[Payload]]:
    ids = {name: zone.id for name, zone in inventory.items()}
    ids["Agents"] = agent
    result: dict[Pair, list[Payload]] = defaultdict(list)
    for flow in policy.allowNew:
        src, dst = ids[flow.source.zone], ids[flow.destination.zone]
        if agent not in (src, dst):
            raise UnifiError("unrelated zone pair in agent policy")
        result[src, dst].append(
            rule(
                flow.name,
                endpoint(src, [str(flow.source.address)], []),
                endpoint(dst, [str(flow.destination.address)], flow.ports),
                protocol=flow.protocol,
                state="NEW",
            )
        )

    gateway = ids["Gateway"]
    result[agent, gateway].append(
        rule(
            "dhcp",
            endpoint(agent, [], [policy.dhcp.client]),
            endpoint(gateway, [], [policy.dhcp.server]),
            protocol="udp",
            state="NEW",
        )
    )
    external = ids["External"]
    if not policy.nonPublic:
        raise UnifiError("missing non-public ranges")
    result[agent, external].append(
        rule(
            "internet",
            endpoint(agent, [str(policy.zoltar)], []),
            endpoint(external, [str(network) for network in policy.nonPublic], [], invert=True),
            state="NEW",
        )
    )
    for src, dst in list(result):
        result[dst, src].append(
            rule(
                f"reply/{dst}/{src}",
                {"zoneId": dst},
                {"zoneId": src},
                state="ESTABLISHED",
            )
        )
    for other in set(ids.values()):
        for src, dst in {(agent, other), (other, agent)}:
            result[src, dst].append(rule(f"deny/{src}/{dst}", {"zoneId": src}, {"zoneId": dst}))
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


def firewall_plan(
    site: Site, desired: dict[Pair, list[Payload]], *, new_zone: bool
) -> list[Change]:
    actual: dict[str, Payload] = {}
    by_pair: dict[Pair, set[str]] = defaultdict(set)
    expected = {str(body["name"]): pair for pair, group in desired.items() for body in group}
    for item in site.list_all(POLICIES):
        existing = Existing.model_validate(item)
        pair = existing.source.zoneId, existing.destination.zoneId
        if existing.metadata.origin == "USER_DEFINED":
            by_pair[pair].add(existing.id)
        if existing.name.startswith(PREFIX):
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
            comparable = {
                k: v
                for k, v in current.items()
                if k not in {"metadata", "index", "id", "reportFlowEnabled", "description"}
                and v is not None
            }
            if comparable != body:
                changes.append(Change("PUT", f"{POLICIES}/{current['id']}", body))
        if new_zone:
            continue
        query = urlencode({"sourceFirewallZoneId": pair[0], "destinationFirewallZoneId": pair[1]})
        path = f"{POLICIES}/ordering?{query}"
        order = Order.model_validate(site.read(path).get("orderedFirewallPolicyIds"))
        before, after = order.beforeSystemDefined, order.afterSystemDefined
        if set(before + after) != by_pair[pair] or len(before + after) != len(by_pair[pair]):
            raise UnifiError("incomplete firewall ordering")
        if set(before) - set(managed):
            raise UnifiError("administrator rule could shadow agent policy")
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
    zone = inventory.get(ZONE)
    network = network_plan(site, policy, zone)
    desired = rules(policy, inventory, zone.id if zone else "<new zone>")
    firewall = firewall_plan(site, desired, new_zone=zone is None)
    return (
        [change for change in network if change.path == "firewall/zones"]
        + firewall
        + [change for change in network if change.path != "firewall/zones"]
    )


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
        pending = plan(site, policy)
        if any(change.phase in phases[: index + 1] for change in pending):
            raise UnifiError("incomplete isolation readback after " + phase)
    if pending:
        raise UnifiError("agent isolation readback failed")
    return applied
