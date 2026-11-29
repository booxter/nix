"""Required-reboot detection and scheduling."""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .model import RebootConfig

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


def schedule_reboot_if_needed(
    scheduler: RebootScheduler,
    config: RebootConfig,
    guard_runner: GuardRunner,
    *,
    now: Callable[[], datetime] = local_now,
    booted_system: Path = Path("/run/booted-system"),
    current_system: Path = Path("/nix/var/nix/profiles/system"),
) -> RebootResult:
    started = now()
    opens = datetime.combine(started.date(), config.start, started.tzinfo)

    # Pin this invocation to today's window, including shutdown's +1 minute.
    # A guard that crosses midnight must not borrow the following night's slot.
    deadline = datetime.combine(started.date(), config.end, started.tzinfo) - timedelta(
        minutes=SHUTDOWN_DELAY_MINUTES
    )

    def remaining_seconds() -> float:
        current = now()
        if current < opens:
            return 0
        return (deadline - current).total_seconds()

    if remaining_seconds() <= 0:
        return RebootResult.WINDOW_CLOSED
    if not reboot_required(booted_system, current_system):
        return RebootResult.NOT_NEEDED

    for command in config.guards:
        remaining = remaining_seconds()
        if remaining <= 0 or not guard_runner.run(command, remaining):
            return RebootResult.WINDOW_CLOSED

    # Deployment may have changed the selected profile while playback held us.
    if not reboot_required(booted_system, current_system):
        return RebootResult.NOT_NEEDED

    # Playback may have cleared only after the deadline, or the clock may have moved.
    if remaining_seconds() <= 0:
        return RebootResult.WINDOW_CLOSED

    scheduler.schedule(REBOOT_MESSAGE)
    return RebootResult.SCHEDULED
