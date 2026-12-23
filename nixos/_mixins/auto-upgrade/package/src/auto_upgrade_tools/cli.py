from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TextIO

from .metrics import hold_description, write_hold_metrics, write_reboot_metric
from .model import GuardConfig, MaintenanceWindow, UpgradeConfig
from .reboot import (
    CommandGuardRunner,
    ShutdownCommand,
    schedule_reboot_if_needed,
    wait_for_guards,
    window_remaining,
)
from .units import Systemd, check_units
from .upgrade import NixUpgrade, UpgradePlan, upgrade


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage NixOS auto-upgrade state.")
    commands = parser.add_subparsers(dest="command", required=True)

    update = commands.add_parser("upgrade", help="build and activate the scheduled upgrade")
    update.add_argument("--config", required=True, type=Path)

    guard = commands.add_parser("guard", help="reject maintenance during an active hold")
    guard.add_argument("--config", required=True, type=Path)

    window = commands.add_parser("check-window", help="skip timer starts outside the reservation")
    window.add_argument("--config", required=True, type=Path)

    units = commands.add_parser("check-units", help="defer maintenance while units are busy")
    units.add_argument("--unit", action="append", default=[])
    units.add_argument("--user", action="append", default=[])

    holds = commands.add_parser("write-hold-metrics", help="export the current hold state")
    holds.add_argument("--config", required=True, type=Path)
    holds.add_argument("--output", required=True, type=Path)

    pending = commands.add_parser("write-reboot-metric", help="record the pending reboot age")
    pending.add_argument("--output", required=True, type=Path)
    pending.add_argument("--state", required=True, type=Path)
    pending.add_argument("--booted-system", type=Path, default=Path("/run/booted-system"))
    pending.add_argument(
        "--current-system", type=Path, default=Path("/nix/var/nix/profiles/system")
    )

    wait = commands.add_parser("wait-for-guards", help="wait for manual switch readiness")
    wait.add_argument("--config", required=True, type=Path)

    reboot = commands.add_parser("reboot-if-needed", help="schedule a reboot for a changed system")
    reboot.add_argument("--config", required=True, type=Path)
    return parser


def guard(config: UpgradeConfig, today: date, stderr: TextIO) -> int:
    hold = config.active_hold(today)
    if hold is None:
        return 0
    print(hold_description(config.hostname, today, hold), file=stderr)
    return 1


def run(arguments: list[str], stderr: TextIO = sys.stderr) -> int:
    args = build_parser().parse_args(arguments)
    today = datetime.now(UTC).astimezone().date()
    if args.command == "upgrade":
        result = upgrade(
            UpgradePlan.load(args.config),
            NixUpgrade(Path(os.environ["RUNTIME_DIRECTORY"])),
            CommandGuardRunner(),
            ShutdownCommand(),
        )
        print(result)
        return 0
    if args.command == "guard":
        return guard(UpgradeConfig.load(args.config), today, stderr)
    if args.command == "check-window":
        remaining = window_remaining(MaintenanceWindow.load(args.config))
        if remaining() <= 0:
            print("Skipping scheduled start outside the maintenance window.", file=stderr)
            return 1
        return 0
    if args.command == "check-units":
        return check_units(Systemd(), args.unit, args.user, stderr)
    if args.command == "write-hold-metrics":
        write_hold_metrics(args.output, UpgradeConfig.load(args.config), today)
        return 0
    if args.command == "write-reboot-metric":
        write_reboot_metric(
            args.output, args.state, int(time.time()), args.booted_system, args.current_system
        )
        return 0
    if args.command == "wait-for-guards":
        wait_for_guards(GuardConfig.load(args.config), CommandGuardRunner())
        return 0
    if args.command == "reboot-if-needed":
        window = MaintenanceWindow.load(args.config)
        result = schedule_reboot_if_needed(
            ShutdownCommand(),
            window,
            CommandGuardRunner(),
            remaining=window_remaining(window),
        )
        print(result)
        return 0
    raise AssertionError(f"unhandled command {args.command}")


def main() -> None:
    try:
        status = run(sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"auto-upgrade-tools: {error}", file=sys.stderr)
        # A failed check must fail ExecCondition, not silently skip the unit.
        status = 255
    raise SystemExit(status)
