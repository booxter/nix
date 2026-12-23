"""Observe activation, metrics and reboot outcomes across an upgrade."""

import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from auto_upgrade_tools.reboot import CommandGuardRunner
from auto_upgrade_tools.upgrade import NixUpgrade, Operation, UpgradePlan, upgrade


@dataclass
class Machine:
    booted: Path
    candidate: Path
    clock: datetime = datetime(2026, 11, 28, 5, 20, tzinfo=UTC)
    build_duration: timedelta = timedelta()
    activation_duration: timedelta = timedelta()
    held: bool = False
    broken: bool = False
    built: bool = False
    activated: Operation | None = None
    rebooted: bool = False

    def allowed(self, command: tuple[str, ...]) -> bool:
        return not self.held

    def build(self, source: str, hostname: str) -> Path:
        self.built = True
        self.clock += self.build_duration
        return self.candidate

    def activate(self, candidate: Path, operation: Operation) -> None:
        if self.broken:
            raise OSError("activation failed")
        self.clock += self.activation_duration
        self.activated = operation

    def schedule(self, message: str) -> None:
        self.rebooted = True

    def upgrade(self, plan: UpgradePlan) -> None:
        upgrade(
            plan,
            self,
            CommandGuardRunner(),
            self,
            now=lambda: self.clock,
            booted_system=self.booted,
            current_system=self.candidate,
        )


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    machine = Machine(tmp_path / "booted", tmp_path / "candidate")
    for profile in (machine.booted, machine.candidate):
        profile.mkdir()
        for name in ("initrd", "kernel", "kernel-modules"):
            (profile / name).symlink_to(f"/nix/store/{profile.name}-{name}")
    return machine


@pytest.fixture
def plan(tmp_path: Path) -> UpgradePlan:
    return UpgradePlan(
        hostname="media",
        source="path:/source",
        holds=(("hold",),),
        reboot=True,
        metric=tmp_path / "success.prom",
        start=time(5, 15),
        end=time(5, 45),
    )


def test_hold_skips_build(machine: Machine, plan: UpgradePlan) -> None:
    machine.held = True
    machine.upgrade(plan)
    assert not machine.built


def test_build_cannot_borrow_next_slot(machine: Machine, plan: UpgradePlan) -> None:
    machine.build_duration = timedelta(days=1)
    machine.upgrade(plan)
    assert machine.built
    assert machine.activated is None
    assert plan.metric and not plan.metric.exists()


def test_activation_failure_prevents_success_and_reboot(
    machine: Machine, plan: UpgradePlan
) -> None:
    machine.broken = True
    with pytest.raises(OSError, match="activation failed"):
        machine.upgrade(plan)
    assert plan.metric and not plan.metric.exists()
    assert not machine.rebooted


@pytest.mark.parametrize("combined", [True, False])
def test_live_switch(machine: Machine, plan: UpgradePlan, combined: bool) -> None:
    plan.reboot = combined
    if combined:
        machine.candidate = machine.booted
    machine.upgrade(plan)
    assert machine.activated == "switch"
    assert plan.metric and plan.metric.exists()
    assert not machine.rebooted


@pytest.mark.parametrize("duration", [timedelta(), timedelta(minutes=25), timedelta(days=1)])
def test_staging_may_finish_late_but_reboot_cannot(
    machine: Machine, plan: UpgradePlan, duration: timedelta
) -> None:
    machine.activation_duration = duration
    machine.upgrade(plan)
    assert machine.activated == "boot"
    assert plan.metric and plan.metric.exists()
    assert machine.rebooted == (duration == timedelta())


def test_hold_command_distinguishes_skip_and_failure(tmp_path: Path) -> None:
    runner = NixUpgrade(tmp_path)
    assert runner.allowed((sys.executable, "-c", "pass"))
    assert not runner.allowed((sys.executable, "-c", "raise SystemExit(254)"))
    with pytest.raises(subprocess.CalledProcessError):
        runner.allowed((sys.executable, "-c", "raise SystemExit(255)"))
