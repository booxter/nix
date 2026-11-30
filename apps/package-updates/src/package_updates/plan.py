from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from package_updates.common import (
    Runner,
    SubprocessRunner,
    ToolPaths,
    UpdateError,
    checked,
    find_repo_root,
    print_error,
)
from package_updates.models import (
    ModuleTarget,
    ModuleTargets,
    OciTargets,
    PackageTarget,
    PackageTargets,
)
from pydantic import ValidationError


@dataclass(frozen=True)
class UpdateJob:
    target: str
    app: str
    runner: str
    branch: str
    title: str


def target_jobs(
    targets: Sequence[PackageTarget | ModuleTarget],
    requested: str,
    *,
    app: str,
    branch_prefix: str,
    title: str,
) -> list[UpdateJob]:
    selected = [target for target in targets if not requested or target.attr == requested]
    if not selected:
        raise UpdateError(f"No {app} targets matched: {requested}")

    return [
        UpdateJob(
            target=target.attr,
            app=app,
            runner="nix-ci-darwin" if target.system == "aarch64-darwin" else "nix-ci",
            branch=branch_prefix + re.sub(r"[^A-Za-z0-9._-]", "-", target.attr),
            title=title.format(target=target.attr),
        )
        for target in selected
    ]


def plan_updates(
    packages: PackageTargets,
    go: ModuleTargets,
    rust: ModuleTargets,
    oci: OciTargets,
    *,
    target: str = "",
    go_target: str = "",
    rust_target: str = "",
    oci_target: str = "",
) -> tuple[UpdateJob, ...]:
    all_targets = not any((target, go_target, rust_target, oci_target))
    jobs: list[UpdateJob] = []
    if all_targets or target:
        jobs.extend(
            target_jobs(
                packages.targets,
                target,
                app="update-packages",
                branch_prefix="ci/package-update-",
                title="packages: update {target}",
            )
        )
    if all_targets or go_target:
        jobs.extend(
            target_jobs(
                go.targets,
                go_target,
                app="update-go-modules",
                branch_prefix="ci/go-module-update-",
                title="{target}: update Go dependencies",
            )
        )
    if all_targets or rust_target:
        jobs.extend(
            target_jobs(
                rust.targets,
                rust_target,
                app="update-rust-crates",
                branch_prefix="ci/rust-crate-update-",
                title="{target}: update Rust dependencies",
            )
        )
    if all_targets or oci_target:
        jobs.extend(
            target_jobs(
                [PackageTarget(attr=name) for name in sorted(oci.root)],
                oci_target,
                app="update-oci-images",
                branch_prefix="ci/oci-image-update-",
                title="{target}: update container image",
            )
        )
    return tuple(jobs)


def run_cli(cli_arguments: Sequence[str] | None, start: Path, runner: Runner) -> int:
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
        oci = OciTargets({})
        if arguments.oci_target or not any(
            (arguments.target, arguments.go_target, arguments.rust_target)
        ):
            output = checked(
                runner.run(
                    [
                        ToolPaths.from_environment().nix,
                        "eval",
                        "--json",
                        "--file",
                        str(inventory / "oci-targets.nix"),
                    ],
                    cwd=repo_root,
                ),
                "loading OCI update targets",
            )
            oci = OciTargets.model_validate_json(output)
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
    return run_cli(cli_arguments, Path.cwd(), SubprocessRunner())
