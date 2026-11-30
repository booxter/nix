from __future__ import annotations

import argparse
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
from package_updates.models import GoTarget, GoTargets, PackageTarget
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

    def _go(self, target: GoTarget, arguments: Sequence[str]) -> str:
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

    def update(self, target: GoTarget) -> tuple[dict[str, str], dict[str, str]]:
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


def update_go_module(target: GoTarget, backend: CommandGoBackend, summary_file: Path) -> None:
    before, after = backend.update(target)
    lines = [
        f"Update Go dependencies for `{target.attr}` and refresh its Nix vendor hash.",
        "",
        "| Module | Previous | Updated |",
        "| --- | --- | --- |",
    ]
    for module in sorted(before.keys() | after.keys()):
        old = before.get(module, "—")
        new = after.get(module, "—")
        if old != new:
            lines.append(f"| `{module}` | `{old}` | `{new}` |")

    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text("\n".join(lines) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Update an in-tree Go module and its Nix vendor hash."
    )
    parser.add_argument("--targets-file", type=Path)
    parser.add_argument("--list-targets", action="store_true")
    parser.add_argument("--target")
    parser.add_argument("--summary-file", type=Path)
    return parser


def run(arguments: argparse.Namespace, repo_root: Path, backend: CommandGoBackend) -> None:
    path = arguments.targets_file or repo_root / "apps/package-updates/go-targets.json"
    targets = GoTargets.model_validate_json(path.read_text())
    if arguments.list_targets:
        for target in targets.targets:
            print(f"{target.attr}\t{target.system}\t{target.directory}")
        return

    selected = next((target for target in targets.targets if target.attr == arguments.target), None)
    if selected is None:
        raise UpdateError(f"No Go update target matched: {arguments.target}")

    summary = arguments.summary_file or repo_root / "go-update-summary.md"
    update_go_module(selected, backend, summary)


def run_cli(cli_arguments: Sequence[str] | None, start: Path) -> int:
    parser = build_parser()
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
        run(arguments, repo_root, backend)
    except (OSError, UpdateError, ValidationError) as error:
        return print_error(error, sys.stderr)
    return 0


def main(cli_arguments: Sequence[str] | None = None) -> int:
    return run_cli(cli_arguments, Path.cwd())
