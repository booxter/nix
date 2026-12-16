from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from package_updates.common import UpdateError, find_repo_root, print_error
from package_updates.models import (
    ModuleTarget,
    ModuleTargets,
    PackageTarget,
    PackageTargets,
)
from pydantic import BaseModel, RootModel, ValidationError


class ImageFiles(BaseModel):
    path: str


class Images(RootModel[dict[str, ImageFiles]]):
    pass


@dataclass(frozen=True)
class UpdateJob:
    target: str
    app: str
    runner: str
    title: str


@dataclass(frozen=True)
class Category:
    targets: Sequence[PackageTarget | ModuleTarget]
    requested: str
    app: str
    title: str

    def jobs(self) -> list[UpdateJob]:
        jobs = [
            UpdateJob(
                target=target.attr,
                app=self.app,
                runner="nix-ci-darwin" if target.system == "aarch64-darwin" else "nix-ci",
                title=self.title.format(target=target.attr),
            )
            for target in self.targets
            if not self.requested or target.attr == self.requested
        ]
        if not jobs:
            raise UpdateError(f"No {self.app} targets matched: {self.requested}")
        return jobs


def plan_updates(
    packages: PackageTargets,
    go: ModuleTargets,
    rust: ModuleTargets,
    oci: Images,
    *,
    target: str = "",
    go_target: str = "",
    rust_target: str = "",
    oci_target: str = "",
) -> tuple[UpdateJob, ...]:
    images = [PackageTarget(attr=name) for name in sorted(oci.root)]
    categories = (
        Category(packages.targets, target, "update-packages", "packages: update {target}"),
        Category(go.targets, go_target, "update-go-modules", "{target}: update Go dependencies"),
        Category(
            rust.targets, rust_target, "update-rust-crates", "{target}: update Rust dependencies"
        ),
        Category(images, oci_target, "update-oci-images", "{target}: update container image"),
    )

    selected = [category for category in categories if category.requested]
    return tuple(job for category in selected or categories for job in category.jobs())


def run_cli(cli_arguments: Sequence[str] | None, start: Path) -> int:
    parser = argparse.ArgumentParser(
        description="Plan scheduled package, Go, Rust, and OCI updates."
    )
    parser.add_argument("--target", default="")
    parser.add_argument("--go-target", default="")
    parser.add_argument("--rust-target", default="")
    parser.add_argument("--oci-target", default="")
    arguments = parser.parse_args(cli_arguments)
    try:
        repo_root = find_repo_root(start)
        inventory = repo_root / "apps/package-updates"
        packages = PackageTargets.model_validate_json((inventory / "targets.json").read_text())
        go = ModuleTargets.model_validate_json((inventory / "go-targets.json").read_text())
        rust = ModuleTargets.model_validate_json((inventory / "rust-targets.json").read_text())
        oci = Images.model_validate_json((inventory / "oci-targets.json").read_text())
        jobs = plan_updates(
            packages,
            go,
            rust,
            oci,
            target=arguments.target,
            go_target=arguments.go_target,
            rust_target=arguments.rust_target,
            oci_target=arguments.oci_target,
        )
        print(json.dumps({"include": [asdict(job) for job in jobs]}, separators=(",", ":")))
    except (OSError, UpdateError, ValidationError) as error:
        return print_error(error, sys.stderr)
    return 0


def main(cli_arguments: Sequence[str] | None = None) -> int:
    return run_cli(cli_arguments, Path.cwd())
