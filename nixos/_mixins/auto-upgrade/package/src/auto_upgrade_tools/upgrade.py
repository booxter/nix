"""Build and activate one pinned NixOS generation within a maintenance slot."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import Field

from .metrics import write_success_metric
from .model import MaintenanceWindow
from .reboot import (
    GuardRunner,
    RebootScheduler,
    local_now,
    reboot_required,
    schedule_reboot_if_needed,
    wait_for_guards,
    window_remaining,
)

Operation = Literal["boot", "switch"]


class UpgradePlan(MaintenanceWindow):
    hostname: str
    source: str
    holds: tuple[Annotated[tuple[str, ...], Field(min_length=1)], ...]
    reboot: bool
    metric: Path | None


class UpgradeRunner(Protocol):
    def allowed(self, command: tuple[str, ...]) -> bool: ...

    def build(self, source: str, hostname: str) -> Path: ...

    def activate(self, candidate: Path, operation: Operation) -> None: ...


@dataclass(frozen=True)
class NixUpgrade:
    directory: Path

    def allowed(self, command: tuple[str, ...]) -> bool:
        result = subprocess.run(command, check=False)
        # Match the standalone reboot unit's ExecCondition exit codes.
        if 1 <= result.returncode <= 254:
            return False
        result.check_returncode()
        return True

    def build(self, source: str, hostname: str) -> Path:
        prepared = subprocess.run(
            ["prepare-source", source, "--root", self.directory],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        target = self.directory / "target"
        installable = (
            f"{prepared.stdout.strip()}#nixosConfigurations.{hostname}.config.system.build.toplevel"
        )
        subprocess.run(
            ["nix", "build", "-L", "--show-trace", "--out-link", target, installable],
            check=True,
        )
        return target.resolve(strict=True)

    def activate(self, candidate: Path, operation: Operation) -> None:
        subprocess.run(["nixos-rebuild", operation, "--store-path", candidate], check=True)


def upgrade(
    plan: UpgradePlan,
    runner: UpgradeRunner,
    guards: GuardRunner,
    scheduler: RebootScheduler,
    *,
    now: Callable[[], datetime] = local_now,
    booted_system: Path = Path("/run/booted-system"),
    current_system: Path = Path("/nix/var/nix/profiles/system"),
) -> str:
    remaining = window_remaining(plan, now=now)

    def admitted() -> bool:
        return (
            remaining() > 0
            and all(runner.allowed(command) for command in plan.holds)
            and wait_for_guards(plan, guards, remaining)
        )

    if not admitted():
        return "Skipping build: maintenance held or window closed."

    candidate = runner.build(plan.source, plan.hostname)
    if not admitted():
        return "Skipping activation: maintenance held or window closed."

    # An admitted activation may finish after the slot closes. Reboot may not.
    stage = plan.reboot and reboot_required(booted_system, candidate)
    runner.activate(candidate, "boot" if stage else "switch")
    if plan.metric:
        write_success_metric(plan.metric, int(now().timestamp()))

    if stage:
        return schedule_reboot_if_needed(
            scheduler,
            plan,
            guards,
            remaining=remaining,
            booted_system=booted_system,
            current_system=current_system,
        )
    return "Activated the new system."
