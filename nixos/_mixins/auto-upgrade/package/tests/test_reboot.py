"""Reboots stay within the window even when playback or the clock delays them."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from auto_upgrade_tools.model import MaintenanceWindow
from auto_upgrade_tools.reboot import (
    REBOOT_MESSAGE,
    CommandGuardRunner,
    RebootResult,
    schedule_reboot_if_needed,
    wait_for_guards,
    window_remaining,
)
from pydantic import ValidationError


def local_time(hour: int, minute: int = 0, second: int = 0, day: int = 28) -> datetime:
    return datetime(2026, 11, day, hour, minute, second, tzinfo=ZoneInfo("America/New_York"))


@dataclass
class Clock:
    current: datetime

    def now(self) -> datetime:
        return self.current


@dataclass
class Scheduler:
    messages: list[str] = field(default_factory=list)

    def schedule(self, message: str) -> None:
        self.messages.append(message)


@dataclass
class Playback:
    clock: Clock
    idle_at: datetime

    def run(self, command: Sequence[str], timeout: float) -> bool:
        deadline = self.clock.current + timedelta(seconds=timeout)
        self.clock.current = min(self.idle_at, deadline)
        return self.idle_at < deadline


@dataclass
class ClockJump:
    clock: Clock
    destination: datetime

    def run(self, command: Sequence[str], timeout: float) -> bool:
        self.clock.current = self.destination
        return True


@dataclass
class Rollback:
    booted: Path
    current: Path

    def run(self, command: Sequence[str], timeout: float) -> bool:
        for name in ("kernel", "initrd", "kernel-modules"):
            (self.current / name).unlink()
            (self.current / name).symlink_to((self.booted / name).readlink())
        return True


@pytest.fixture
def profiles(tmp_path: Path) -> tuple[Path, Path]:
    booted = tmp_path / "booted"
    current = tmp_path / "current"
    booted.mkdir()
    current.mkdir()
    for name in ("initrd", "kernel", "kernel-modules"):
        (booted / name).symlink_to(f"/nix/store/{name}-one")
        (current / name).symlink_to(f"/nix/store/{name}-two")
    return booted, current


@pytest.fixture
def config() -> MaintenanceWindow:
    return MaintenanceWindow(start=time(3, 30), end=time(6, 30), guards=(("playback",),))


@pytest.mark.parametrize("idle_at", [local_time(3, 45), local_time(6, 29, 59)])
def test_playback_clearing_in_time_schedules_one_reboot(
    profiles: tuple[Path, Path], config: MaintenanceWindow, idle_at: datetime
) -> None:
    clock = Clock(local_time(3, 34))
    scheduler = Scheduler()

    result = schedule_reboot_if_needed(
        scheduler,
        config,
        Playback(clock, idle_at),
        remaining=window_remaining(config, now=clock.now),
        booted_system=profiles[0],
        current_system=profiles[1],
    )

    assert result == RebootResult.SCHEDULED
    assert scheduler.messages == [REBOOT_MESSAGE]
    assert clock.current < local_time(6, 30)


@pytest.mark.parametrize("idle_at", [local_time(6, 30), local_time(15, 18)])
def test_playback_hold_expires_at_window_end(
    profiles: tuple[Path, Path], config: MaintenanceWindow, idle_at: datetime
) -> None:
    clock = Clock(local_time(3, 34))
    scheduler = Scheduler()

    result = schedule_reboot_if_needed(
        scheduler,
        config,
        Playback(clock, idle_at),
        remaining=window_remaining(config, now=clock.now),
        booted_system=profiles[0],
        current_system=profiles[1],
    )

    assert result == RebootResult.WINDOW_CLOSED
    assert scheduler.messages == []
    assert clock.current == local_time(6, 30)


@pytest.mark.parametrize("started", [local_time(3, 29), local_time(6, 30), local_time(15)])
def test_starting_outside_window_skips_without_waiting(
    config: MaintenanceWindow, started: datetime
) -> None:
    clock = Clock(started)
    scheduler = Scheduler()
    result = schedule_reboot_if_needed(
        scheduler,
        config,
        Playback(clock, local_time(16)),
        remaining=window_remaining(config, now=clock.now),
    )

    assert result == RebootResult.WINDOW_CLOSED
    assert scheduler.messages == []
    assert clock.current == started


@pytest.mark.parametrize("destination", [local_time(15), local_time(4, day=29), local_time(3)])
def test_clock_changes_during_guard_cannot_move_reboot_outside_original_window(
    profiles: tuple[Path, Path], config: MaintenanceWindow, destination: datetime
) -> None:
    clock = Clock(local_time(3, 34))
    scheduler = Scheduler()
    result = schedule_reboot_if_needed(
        scheduler,
        config,
        ClockJump(clock, destination),
        remaining=window_remaining(config, now=clock.now),
        booted_system=profiles[0],
        current_system=profiles[1],
    )

    assert result == RebootResult.WINDOW_CLOSED
    assert scheduler.messages == []


def test_matching_profile_does_not_wait_for_playback(
    profiles: tuple[Path, Path], config: MaintenanceWindow
) -> None:
    clock = Clock(local_time(3, 34))
    scheduler = Scheduler()
    result = schedule_reboot_if_needed(
        scheduler,
        config,
        Playback(clock, local_time(16)),
        remaining=window_remaining(config, now=clock.now),
        booted_system=profiles[0],
        current_system=profiles[0],
    )

    assert result == RebootResult.NOT_NEEDED
    assert scheduler.messages == []
    assert clock.current == local_time(3, 34)


def test_guard_command_expires_and_failures_are_not_ignored() -> None:
    runner = CommandGuardRunner()
    assert not runner.run((sys.executable, "-c", "import time; time.sleep(60)"), 0.1)
    assert not runner.run((sys.executable, "-c", "raise SystemExit(75)"), 5)
    assert runner.run((sys.executable, "-c", "pass"), 5)
    with pytest.raises(subprocess.CalledProcessError):
        runner.run((sys.executable, "-c", "raise SystemExit(1)"), 5)


def test_wait_needs_all_guards_idle_at_once(config: MaintenanceWindow) -> None:
    elapsed = 0.0

    def advance(delay: float) -> None:
        nonlocal elapsed
        elapsed += delay

    class BusyServices:
        def run(self, command: Sequence[str], timeout: float) -> bool:
            if command[0] == "playback":
                return elapsed == 0
            return elapsed > 0

    config.guards = (("playback",), ("refresh",))
    assert not wait_for_guards(config, BusyServices(), lambda: 45 - elapsed, sleep=advance)
    assert elapsed == 45


def test_rollback_during_playback_hold_cancels_unneeded_reboot(
    profiles: tuple[Path, Path], config: MaintenanceWindow
) -> None:
    scheduler = Scheduler()
    clock = Clock(local_time(3, 34))
    result = schedule_reboot_if_needed(
        scheduler,
        config,
        Rollback(*profiles),
        remaining=window_remaining(config, now=clock.now),
        booted_system=profiles[0],
        current_system=profiles[1],
    )

    assert result == RebootResult.NOT_NEEDED
    assert scheduler.messages == []


@pytest.mark.parametrize(
    ("start", "end"), [("06:30", "03:30"), ("03:30", "03:30"), ("03:30Z", "06:30Z")]
)
def test_invalid_windows_are_rejected(start: str, end: str) -> None:
    with pytest.raises(ValidationError):
        MaintenanceWindow(start=start, end=end)
