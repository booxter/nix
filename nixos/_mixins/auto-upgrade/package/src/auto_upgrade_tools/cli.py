from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TextIO

from .metrics import hold_description, write_hold_metrics, write_reboot_metric, write_success_metric
from .model import GuardConfig, MaintenanceWindow, UpgradeConfig
from .reboot import (
    CommandGuardRunner,
    ShutdownCommand,
    schedule_reboot_if_needed,
    wait_for_guards,
    window_remaining,
)
from .upgrade import NixUpgrade, UpgradePlan, upgrade


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage NixOS auto-upgrade state.")
    commands = parser.add_subparsers(dest="command", required=True)

    update = commands.add_parser("upgrade", help="build and activate the scheduled upgrade")
    update.add_argument("--config", required=True, type=Path)

    guard = commands.add_parser("guard", help="reject maintenance during an active hold")
    guard.add_argument("--config", required=True, type=Path)

    holds = commands.add_parser("write-hold-metrics", help="export the current hold state")
    holds.add_argument("--config", required=True, type=Path)
    holds.add_argument("--output", required=True, type=Path)

    success = commands.add_parser("write-success-metric", help="record a successful upgrade")
    success.add_argument("--output", required=True, type=Path)

    pending = commands.add_parser("write-reboot-metric", help="record the pending reboot age")
    pending.add_argument("--output", required=True, type=Path)
    pending.add_argument("--state", required=True, type=Path)
    pending.add_argument("--booted-system", type=Path, default=Path("/run/booted-system"))
    pending.add_argument(
        "--current-system", type=Path, default=Path("/nix/var/nix/profiles/system")
    )

    window = commands.add_parser("check-window", help="wait for guards within the upgrade slot")
    window.add_argument("--config", required=True, type=Path)

    wait = commands.add_parser("wait-for-guards", help="wait for manual switch readiness")
    wait.add_argument("--config", required=True, type=Path)

    reboot = commands.add_parser("reboot-if-needed", help="schedule a reboot for a changed system")
    reboot.add_argument("--config", required=True, type=Path)
    reboot.add_argument("--shutdown-executable", required=True, type=Path)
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
            ShutdownCommand(Path("shutdown")),
        )
        print(result)
        return 0
    if args.command == "guard":
        return guard(UpgradeConfig.load(args.config), today, stderr)
    if args.command == "write-hold-metrics":
        write_hold_metrics(args.output, UpgradeConfig.load(args.config), today)
        return 0
    if args.command == "write-success-metric":
        write_success_metric(args.output, int(time.time()))
        return 0
    if args.command == "write-reboot-metric":
        write_reboot_metric(
            args.output, args.state, int(time.time()), args.booted_system, args.current_system
        )
        return 0
    if args.command == "wait-for-guards":
        wait_for_guards(GuardConfig.load(args.config), CommandGuardRunner())
        return 0
    if args.command == "check-window":
        window = MaintenanceWindow.load(args.config)
        if wait_for_guards(window, CommandGuardRunner(), window_remaining(window)):
            return 0
        print("Outside the allocated upgrade window.", file=stderr)
        return 1
    if args.command == "reboot-if-needed":
        window = MaintenanceWindow.load(args.config)
        result = schedule_reboot_if_needed(
            ShutdownCommand(args.shutdown_executable),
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
