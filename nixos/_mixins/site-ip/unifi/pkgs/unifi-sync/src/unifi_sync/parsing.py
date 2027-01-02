from __future__ import annotations

import ipaddress
import json
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

from .dns import DnsRecordSpec, normalize_dns_name, parse_records
from .errors import UnifiError
from .firewall import Policy
from .models import (
    Arguments,
    ClasslessStaticRouteSpec,
    DhcpCustomOptionSpec,
    DhcpRangeSpec,
    ReservationSpec,
    StaticRouteSpec,
)

MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
DEFAULT_GROUP_NAMES = {"default"}


def normalize_mac(mac: str) -> str:
    cleaned = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(cleaned) != 12:
        raise UnifiError(f"invalid MAC address: {mac}")

    normalized = ":".join(cleaned[i : i + 2] for i in range(0, 12, 2)).lower()
    if not MAC_RE.match(normalized):
        raise UnifiError(f"invalid MAC address: {mac}")
    return normalized


def format_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True)


def _id(item: dict[str, Any]) -> str:
    value = item.get("_id")
    return str(value) if value is not None else "<missing-id>"


def choose_network_by_ip(
    networks: list[dict[str, Any]], fixed_ip: ipaddress.IPv4Address
) -> dict[str, Any]:
    matches: list[tuple[int, dict[str, Any]]] = []
    for network in networks:
        subnet = network.get("ip_subnet")
        if not subnet:
            continue

        try:
            parsed = ipaddress.ip_network(subnet, strict=False)
        except ValueError:
            continue

        if fixed_ip in parsed:
            matches.append((parsed.prefixlen, network))

    if not matches:
        raise UnifiError(f"no UniFi networkconf contains IP {fixed_ip}")

    matches.sort(key=lambda item: item[0], reverse=True)
    best_prefix = matches[0][0]
    best = [network for prefixlen, network in matches if prefixlen == best_prefix]

    if len(best) > 1:
        choices = ", ".join(
            f"{network.get('name', '<unnamed>')}({_id(network)})" for network in best
        )
        raise UnifiError(
            f"multiple networkconf entries match {fixed_ip} with the same prefix length: {choices}"
        )

    return best[0]


def build_clients_by_mac(clients: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_mac: dict[str, dict[str, Any]] = {}
    for client in clients:
        candidate = client.get("mac")
        if not isinstance(candidate, str):
            continue
        try:
            normalized = normalize_mac(candidate)
        except UnifiError:
            continue
        by_mac[normalized] = client
    return by_mac


def choose_usergroup(groups: list[dict[str, Any]], explicit_id: str) -> dict[str, Any]:
    if explicit_id:
        for group in groups:
            if group.get("_id") == explicit_id:
                return group
        raise UnifiError(f"user group not found: {explicit_id}")

    if len(groups) == 1:
        return groups[0]

    default_matches = [
        group
        for group in groups
        if isinstance(group.get("name"), str)
        and group["name"].strip().lower() in DEFAULT_GROUP_NAMES
    ]
    if len(default_matches) == 1:
        return default_matches[0]

    choices = ", ".join(f"{group.get('name', '<unnamed>')}({_id(group)})" for group in groups)
    raise UnifiError(
        "cannot choose a user group automatically; pass --usergroup-id. "
        f"Available groups: {choices}"
    )


def parse_inventory_reservations(decoded: object) -> list[ReservationSpec]:
    if not isinstance(decoded, list):
        raise UnifiError("inventory JSON must be a list of reservation objects")

    reservations: list[ReservationSpec] = []
    for index, item in enumerate(decoded):
        if not isinstance(item, dict):
            raise UnifiError(f"inventory item {index} is not an object")

        hostname = item.get("hostname")
        mac = item.get("mac")
        fixed_ip = item.get("ip")

        if not isinstance(hostname, str) or not hostname.strip():
            raise UnifiError(f"inventory item {index} is missing hostname")
        if not isinstance(mac, str):
            raise UnifiError(f"inventory item {index} is missing mac")
        if not isinstance(fixed_ip, str):
            raise UnifiError(f"inventory item {index} is missing ip")

        parsed_ip = ipaddress.ip_address(fixed_ip)
        if not isinstance(parsed_ip, ipaddress.IPv4Address):
            raise UnifiError(f"inventory item {index} uses non-IPv4 address: {fixed_ip}")

        reservations.append(
            ReservationSpec(
                hostname=hostname.strip(),
                mac=normalize_mac(mac),
                fixed_ip=parsed_ip,
            )
        )

    return reservations


def parse_dhcp_range(decoded: object) -> DhcpRangeSpec:
    if not isinstance(decoded, dict):
        raise UnifiError("DHCP range JSON must be an object")

    start = decoded.get("start")
    end = decoded.get("end")
    if not isinstance(start, str) or not isinstance(end, str):
        raise UnifiError("DHCP range JSON must contain string start and end fields")

    start_ip = ipaddress.ip_address(start)
    end_ip = ipaddress.ip_address(end)
    if not isinstance(start_ip, ipaddress.IPv4Address) or not isinstance(
        end_ip, ipaddress.IPv4Address
    ):
        raise UnifiError("only IPv4 DHCP ranges are supported by this tool")
    if start_ip > end_ip:
        raise UnifiError(f"invalid DHCP range: {start_ip} is after {end_ip}")

    return DhcpRangeSpec(start=start_ip, end=end_ip)


def parse_domain_search(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(normalize_dns_name(domain) for domain in values)


def normalize_tftp_server(value: str) -> str:
    normalized = value.strip().rstrip(".")
    if not normalized:
        raise UnifiError("TFTP server must not be empty")

    try:
        parsed_ip = ipaddress.ip_address(normalized)
    except ValueError:
        return normalize_dns_name(normalized)

    if not isinstance(parsed_ip, ipaddress.IPv4Address):
        raise UnifiError(f"TFTP server must be an IPv4 address or hostname: {value}")
    return str(parsed_ip)


def normalize_bootfile(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise UnifiError("bootfile must not be empty")
    if any(ord(character) < 32 for character in normalized):
        raise UnifiError("bootfile must not contain control characters")
    if len(normalized.encode("utf-8")) > 256:
        raise UnifiError("bootfile is too long")
    return normalized


def parse_dhcp_option(decoded: object) -> DhcpCustomOptionSpec:
    if not isinstance(decoded, dict):
        raise UnifiError("DHCP option must be an object")
    code = decoded.get("code")
    if type(code) is not int or not 1 <= code <= 254:
        raise UnifiError("DHCP option code must be between 1 and 254")
    name = decoded.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9]+", name):
        raise UnifiError("DHCP option name must contain only letters and numbers")
    if decoded.get("type") != "text" or decoded.get("encoding") != "text":
        raise UnifiError("DHCP option type and encoding must be text")
    signed = decoded.get("signed")
    if not isinstance(signed, bool):
        raise UnifiError("DHCP option must contain boolean signed")
    return DhcpCustomOptionSpec(
        code=code, name=name, option_type="text", signed=signed, encoding="text"
    )


def parse_static_routes(decoded: object) -> list[StaticRouteSpec]:
    if not isinstance(decoded, list):
        raise UnifiError("static routes JSON must be a list")

    routes: list[StaticRouteSpec] = []
    for index, item in enumerate(decoded):
        if not isinstance(item, dict):
            raise UnifiError(f"static route item {index} is not an object")

        name = item.get("name")
        destination = item.get("destination", item.get("network"))
        next_hop = item.get("nextHop", item.get("next_hop"))
        distance = item.get("distance", 1)
        enabled = item.get("enabled", True)

        if not isinstance(name, str) or not name.strip():
            raise UnifiError(f"static route item {index} is missing name")
        if not isinstance(destination, str):
            raise UnifiError(f"static route item {index} is missing destination")
        if not isinstance(next_hop, str):
            raise UnifiError(f"static route item {index} is missing nextHop")
        if isinstance(distance, bool) or not isinstance(distance, int):
            raise UnifiError(f"static route item {index} has non-integer distance: {distance!r}")
        if distance < 1 or distance > 255:
            raise UnifiError(f"static route item {index} distance must be between 1 and 255")
        if not isinstance(enabled, bool):
            raise UnifiError(f"static route item {index} enabled must be boolean")

        parsed_destination = ipaddress.ip_network(destination, strict=False)
        if not isinstance(parsed_destination, ipaddress.IPv4Network):
            raise UnifiError(f"static route item {index} destination is not IPv4: {destination}")
        parsed_next_hop = ipaddress.ip_address(next_hop)
        if not isinstance(parsed_next_hop, ipaddress.IPv4Address):
            raise UnifiError(f"static route item {index} nextHop is not IPv4: {next_hop}")

        routes.append(
            StaticRouteSpec(
                name=name.strip(),
                destination=parsed_destination,
                next_hop=parsed_next_hop,
                distance=distance,
                enabled=enabled,
            )
        )

    return routes


def parse_classless_static_routes(decoded: object) -> tuple[ClasslessStaticRouteSpec, ...] | None:
    if not isinstance(decoded, list):
        raise UnifiError("classless static routes JSON must be a list")

    routes: list[ClasslessStaticRouteSpec] = []
    for index, item in enumerate(decoded):
        if not isinstance(item, dict):
            raise UnifiError(f"classless static route item {index} is not an object")

        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise UnifiError(f"classless static route item {index} enabled must be boolean")
        if not enabled:
            continue

        destination = item.get("destination", item.get("network"))
        next_hop = item.get("nextHop", item.get("next_hop", item.get("router")))

        if not isinstance(destination, str):
            raise UnifiError(f"classless static route item {index} is missing destination")
        if not isinstance(next_hop, str):
            raise UnifiError(f"classless static route item {index} is missing nextHop")

        parsed_destination = ipaddress.ip_network(destination, strict=False)
        if not isinstance(parsed_destination, ipaddress.IPv4Network):
            raise UnifiError(
                f"classless static route item {index} destination is not IPv4: {destination}"
            )

        parsed_next_hop = ipaddress.ip_address(next_hop)
        if not isinstance(parsed_next_hop, ipaddress.IPv4Address):
            raise UnifiError(f"classless static route item {index} nextHop is not IPv4: {next_hop}")

        routes.append(
            ClasslessStaticRouteSpec(
                destination=parsed_destination,
                next_hop=parsed_next_hop,
            )
        )

    if not routes:
        return None

    return tuple(routes)


class DhcpSettings(BaseModel, extra="forbid"):
    range: Annotated[DhcpRangeSpec, BeforeValidator(parse_dhcp_range)]
    domainName: Annotated[str, AfterValidator(normalize_dns_name)]
    domainSearch: Annotated[
        tuple[str, ...], Field(min_length=1), AfterValidator(parse_domain_search)
    ]
    domainSearchOption: Annotated[DhcpCustomOptionSpec, BeforeValidator(parse_dhcp_option)]
    classlessStaticRoutes: Annotated[
        tuple[ClasslessStaticRouteSpec, ...] | None, BeforeValidator(parse_classless_static_routes)
    ]
    classlessStaticRoutesOption: Annotated[DhcpCustomOptionSpec, BeforeValidator(parse_dhcp_option)]
    tftpServer: Annotated[str, AfterValidator(normalize_tftp_server)]
    bootfile: Annotated[str, AfterValidator(normalize_bootfile)]


class Inventory(BaseModel, extra="forbid"):
    baseUrl: str
    site: str = Field(min_length=1)
    agentNetwork: Policy | None = None
    dhcp: DhcpSettings | None = None
    reservations: Annotated[list[ReservationSpec], BeforeValidator(parse_inventory_reservations)]
    staticRoutes: Annotated[list[StaticRouteSpec], BeforeValidator(parse_static_routes)] | None = (
        None
    )
    dnsRecords: Annotated[list[DnsRecordSpec], BeforeValidator(parse_records)] | None = None


def render_classless_static_routes_option(
    routes: tuple[ClasslessStaticRouteSpec, ...],
) -> str:
    values: list[str] = []
    for route in routes:
        values.extend([str(route.destination), str(route.next_hop)])
    return ",".join(values)


def build_single_reservation(args: Arguments) -> ReservationSpec:
    if not args.mac and not args.ip and not args.hostname:
        raise UnifiError("single-client mode requires at least --mac and --ip")
    if not args.mac or not args.ip:
        raise UnifiError("single-client mode requires both --mac and --ip")

    fixed_ip = ipaddress.ip_address(args.ip)
    if not isinstance(fixed_ip, ipaddress.IPv4Address):
        raise UnifiError("only IPv4 fixed reservations are supported by this tool")

    hostname = args.hostname.strip() or None
    return ReservationSpec(
        hostname=hostname,
        mac=normalize_mac(args.mac),
        fixed_ip=fixed_ip,
    )


def load_reservations(
    args: Arguments, reservations: list[ReservationSpec]
) -> tuple[str, list[ReservationSpec]]:
    single = args.mac or args.ip or args.hostname
    if args.no_reservations_update:
        if single:
            raise UnifiError("cannot disable reservations in single-client mode")
        return "disabled", []
    if single:
        return "single", [build_single_reservation(args)]
    return "inventory", reservations
