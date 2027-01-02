from __future__ import annotations

import argparse
import os


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="unifi-sync",
        description="Sync UniFi networks, firewall policies, reservations, DHCP, DNS and routes.",
    )
    parser.add_argument("--mac", help="Client MAC address for single-client mode.")
    parser.add_argument("--ip", help="Fixed IPv4 address for single-client mode.")
    parser.add_argument(
        "--hostname",
        default="",
        help="Optional Local DNS Record hostname for single-client mode.",
    )
    parser.add_argument(
        "--inventory-json",
        default=os.environ.get("UNIFI_INVENTORY_JSON", ""),
        help="Site configuration. Defaults to UNIFI_INVENTORY_JSON.",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("UNIFI_API_KEY", ""),
        help="UniFi API key. Defaults to UNIFI_API_KEY.",
    )
    parser.add_argument(
        "--network-id",
        default="",
        help="Optional network _id. If omitted, the app matches each reservation by IP subnet.",
    )
    parser.add_argument(
        "--create-known-client",
        action="store_true",
        help="Create a known-client placeholder when a single-client MAC does not already exist.",
    )
    parser.add_argument(
        "--client-name",
        default="reservation-test",
        help="Optional client alias used when --create-known-client creates a placeholder record.",
    )
    parser.add_argument(
        "--usergroup-id",
        default="",
        help="Optional UniFi user group _id used for known-client creation.",
    )
    parser.add_argument(
        "--insecure-tls",
        action="store_true",
        help=(
            "Disable UniFi TLS certificate verification. "
            "Intended only for temporary local troubleshooting."
        ),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Print request flow details.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned UniFi changes without applying them.",
    )
    parser.add_argument(
        "--no-reservations-update",
        action="store_true",
        help="Do not update UniFi known-client reservations.",
    )
    parser.add_argument(
        "--no-create-known-clients",
        action="store_true",
        help="Do not create placeholder known clients for missing inventory MACs.",
    )
    parser.add_argument(
        "--no-local-dns-record",
        action="store_true",
        help="Do not touch the Local DNS Record field.",
    )
    parser.add_argument("--no-dhcp-range-update", action="store_true")
    parser.add_argument("--no-classless-static-routes-update", action="store_true")
    parser.add_argument("--no-netboot-update", action="store_true")
    parser.add_argument("--no-dns-records-update", action="store_true")
    parser.add_argument("--no-static-routes-update", action="store_true")
    return parser
