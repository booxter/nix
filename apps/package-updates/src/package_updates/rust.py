from __future__ import annotations

import os
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

from package_updates.common import (
    Runner,
    SubprocessRunner,
    UpdateError,
    checked,
    find_repo_root,
    print_error,
)
from package_updates.models import ModuleTarget
from package_updates.module_updates import build_parser, run
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class LockedCrate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    version: str


class CargoLock(BaseModel):
    model_config = ConfigDict(extra="ignore")

    packages: tuple[LockedCrate, ...] = Field(alias="package")

    def versions(self) -> dict[str, str]:
        versions: dict[str, set[str]] = {}
        for package in self.packages:
            versions.setdefault(package.name, set()).add(package.version)
        return {name: ", ".join(sorted(values)) for name, values in versions.items()}


def lock_versions(path: Path) -> dict[str, str]:
    return CargoLock.model_validate(tomllib.loads(path.read_text())).versions()


class CommandCargoBackend:
    def __init__(self, repo_root: Path, runner: Runner, cargo: str, rustc: str) -> None:
        self.repo_root = repo_root
        self.runner = runner
        self.cargo = cargo
        self.rustc = rustc

    def update(self, target: ModuleTarget) -> tuple[dict[str, str], dict[str, str]]:
        directory = self.repo_root / target.directory
        lockfile = directory / "Cargo.lock"
        before = lock_versions(lockfile)
        checked(
            self.runner.run(
                [
                    self.cargo,
                    "update",
                    "--config",
                    'resolver.incompatible-rust-versions="fallback"',
                ],
                cwd=directory,
                # Without a manifest MSRV, Cargo uses this Nix-pinned compiler
                # when preferring compatible dependency releases.
                environment={"RUSTC": self.rustc},
            ),
            f"Rust dependency update for {target.attr}",
        )
        return before, lock_versions(lockfile)


def run_cli(cli_arguments: Sequence[str] | None, start: Path) -> int:
    parser = build_parser("Update an in-tree Rust package's Cargo lockfile.")
    arguments = parser.parse_args(cli_arguments)
    if not arguments.list_targets and not arguments.target:
        parser.error("--target is required unless --list-targets is used")

    try:
        repo_root = find_repo_root(start)
        backend = CommandCargoBackend(
            repo_root,
            SubprocessRunner(),
            os.environ.get("PACKAGE_UPDATES_CARGO", "cargo"),
            os.environ.get("PACKAGE_UPDATES_RUSTC", "rustc"),
        )
        run(arguments, repo_root, backend, language="Rust")
    except (OSError, UpdateError, ValidationError, tomllib.TOMLDecodeError) as error:
        return print_error(error, sys.stderr)
    return 0


def main(cli_arguments: Sequence[str] | None = None) -> int:
    return run_cli(cli_arguments, Path.cwd())
