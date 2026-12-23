"""Required-reboot detection and scheduling."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .model import MaintenanceWindow

SYSTEM_LINKS = ("initrd", "kernel", "kernel-modules")
REBOOT_MESSAGE = "Rebooting to activate staged NixOS kernel, initrd, or module upgrade"
SHUTDOWN_DELAY_MINUTES = 1


class RebootResult(StrEnum):
    NOT_NEEDED = "Booted kernel, initrd, and modules match; no reboot needed."
    WINDOW_CLOSED = "Skipping reboot: its maintenance window has expired or has not opened."
    SCHEDULED = "Booted kernel, initrd, or modules changed; scheduling reboot."


def local_now() -> datetime:
    return datetime.now(UTC).astimezone()


def system_link_targets(profile: Path) -> tuple[str, ...]:
    return tuple(str((profile / name).readlink()) for name in SYSTEM_LINKS)


def reboot_required(booted_system: Path, current_system: Path) -> bool:
    return system_link_targets(booted_system) != system_link_targets(current_system)


class RebootScheduler(Protocol):
    def schedule(self, message: str) -> None: ...


class GuardRunner(Protocol):
    def run(self, command: Sequence[str], timeout: float) -> bool: ...


class CommandGuardRunner:
    def run(self, command: Sequence[str], timeout: float) -> bool:
        try:
            subprocess.run(command, check=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
        return True


@dataclass(frozen=True)
class ShutdownCommand:
    executable: Path

    def schedule(self, message: str) -> None:
        subprocess.run(
            [self.executable, "-r", f"+{SHUTDOWN_DELAY_MINUTES}", message],
            check=True,
        )


def window_remaining(
    config: MaintenanceWindow,
    *,
    now: Callable[[], datetime] = local_now,
    reserve_minutes: int = 0,
) -> Callable[[], float]:
    started = now()
    if config.weekday is not None and config.weekday != started.weekday():
        return lambda: 0
    opens = datetime.combine(started.date(), config.start, started.tzinfo)

    # A guard that crosses midnight must not borrow the following night's slot.
    deadline = datetime.combine(started.date(), config.end, started.tzinfo) - timedelta(
        minutes=reserve_minutes
    )

    def remaining_seconds() -> float:
        current = now()
        if current < opens:
            return 0
        return (deadline - current).total_seconds()

    return remaining_seconds


def guards_clear(
    config: MaintenanceWindow, guard_runner: GuardRunner, remaining_seconds: Callable[[], float]
) -> bool:
    for command in config.guards:
        remaining = remaining_seconds()
        if remaining <= 0 or not guard_runner.run(command, remaining):
            return False
    return remaining_seconds() > 0


def schedule_reboot_if_needed(
    scheduler: RebootScheduler,
    config: MaintenanceWindow,
    guard_runner: GuardRunner,
    *,
    now: Callable[[], datetime] = local_now,
    booted_system: Path = Path("/run/booted-system"),
    current_system: Path = Path("/nix/var/nix/profiles/system"),
) -> RebootResult:
    remaining = window_remaining(config, now=now, reserve_minutes=SHUTDOWN_DELAY_MINUTES)
    if remaining() <= 0:
        return RebootResult.WINDOW_CLOSED
    if not reboot_required(booted_system, current_system):
        return RebootResult.NOT_NEEDED
    if not guards_clear(config, guard_runner, remaining):
        return RebootResult.WINDOW_CLOSED

    # Deployment may have changed the selected profile while playback held us.
    if not reboot_required(booted_system, current_system):
        return RebootResult.NOT_NEEDED

    if remaining() <= 0:
        return RebootResult.WINDOW_CLOSED
    scheduler.schedule(REBOOT_MESSAGE)
    return RebootResult.SCHEDULED
