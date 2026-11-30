from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from package_updates.common import (
    Runner,
    SubprocessRunner,
    ToolPaths,
    UpdateError,
    checked,
    find_repo_root,
    print_error,
)
from package_updates.models import ModuleTarget, PackageTarget
from package_updates.module_updates import build_parser, run
from package_updates.packages import CommandPackageBackend
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Requirement(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str = Field(alias="Path")
    version: str = Field(alias="Version")


class GoMod(BaseModel):
    model_config = ConfigDict(extra="ignore")

    require: tuple[Requirement, ...] = Field(default=(), alias="Require")

    def versions(self) -> dict[str, str]:
        return {requirement.path: requirement.version for requirement in self.require}


class HashUpdater(Protocol):
    def update(self, target: PackageTarget) -> None: ...


class CommandGoBackend:
    def __init__(self, repo_root: Path, runner: Runner, go: str, hashes: HashUpdater) -> None:
        self.repo_root = repo_root
        self.runner = runner
        self.go = go
        self.hashes = hashes

    def _go(self, target: ModuleTarget, arguments: Sequence[str]) -> str:
        architecture, _, operating_system = target.system.partition("-")
        return checked(
            self.runner.run(
                [self.go, *arguments],
                cwd=self.repo_root / target.directory,
                environment={
                    # Nix owns the compiler version; updates must not download one.
                    "GOTOOLCHAIN": "local",
                    "GOWORK": "off",
                    # Go expands ./... for this platform, including when run on another OS.
                    "GOOS": operating_system,
                    "GOARCH": "amd64" if architecture == "x86_64" else "arm64",
                },
            ),
            f"Go dependency update for {target.attr}",
        )

    def update(self, target: ModuleTarget) -> tuple[dict[str, str], dict[str, str]]:
        before = GoMod.model_validate_json(self._go(target, ["mod", "edit", "-json"]))
        self._go(target, ["get", "-u", "-t", "./..."])
        self._go(target, ["mod", "tidy"])
        after = GoMod.model_validate_json(self._go(target, ["mod", "edit", "-json"]))

        self.hashes.update(
            PackageTarget(
                attr=target.attr,
                system=target.system,
                nixUpdateArgs=("--version=skip",),
            )
        )
        return before.versions(), after.versions()


def run_cli(cli_arguments: Sequence[str] | None, start: Path) -> int:
    parser = build_parser("Update an in-tree Go module and its Nix vendor hash.")
    arguments = parser.parse_args(cli_arguments)
    if not arguments.list_targets and not arguments.target:
        parser.error("--target is required unless --list-targets is used")

    try:
        repo_root = find_repo_root(start)
        runner = SubprocessRunner()
        hashes = CommandPackageBackend(repo_root, ToolPaths.from_environment(), runner)
        backend = CommandGoBackend(
            repo_root, runner, os.environ.get("PACKAGE_UPDATES_GO", "go"), hashes
        )
        run(arguments, repo_root, backend, language="Go")
    except (OSError, UpdateError, ValidationError) as error:
        return print_error(error, sys.stderr)
    return 0


def main(cli_arguments: Sequence[str] | None = None) -> int:
    return run_cli(cli_arguments, Path.cwd())
