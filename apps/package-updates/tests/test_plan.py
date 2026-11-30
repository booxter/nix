from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from package_updates.common import CommandResult, UpdateError
from package_updates.models import (
    ModuleTarget,
    ModuleTargets,
    OciTargets,
    PackageTarget,
    PackageTargets,
)
from package_updates.plan import UpdateJob, plan_updates, run_cli

Inventories = tuple[PackageTargets, ModuleTargets, ModuleTargets, OciTargets]

OCI_DATA = {
    "registry/image": {
        "image": "example/image",
        "tag": "1.0.0",
        "digest": "sha256:123",
        "hash": "sha256-example",
        "path": "images/example.nix",
    }
}


@pytest.fixture
def inventories() -> Inventories:
    return (
        PackageTargets(
            targets=(
                PackageTarget(attr="linux/package"),
                PackageTarget(attr="mac.app", system="aarch64-darwin"),
            )
        ),
        ModuleTargets(
            targets=(ModuleTarget(attr="go-tool", system="aarch64-darwin", directory="tool"),)
        ),
        ModuleTargets(
            targets=(ModuleTarget(attr="rust-tool", system="x86_64-linux", directory="crate"),)
        ),
        OciTargets.model_validate(OCI_DATA),
    )


def test_plans_all_targets_with_existing_pr_metadata(
    inventories: Inventories,
) -> None:
    jobs = plan_updates(*inventories)
    assert jobs == (
        UpdateJob(
            target="linux/package",
            app="update-packages",
            runner="nix-ci",
            branch="ci/package-update-linux-package",
            title="packages: update linux/package",
        ),
        UpdateJob(
            target="mac.app",
            app="update-packages",
            runner="nix-ci-darwin",
            branch="ci/package-update-mac.app",
            title="packages: update mac.app",
        ),
        UpdateJob(
            target="go-tool",
            app="update-go-modules",
            runner="nix-ci-darwin",
            branch="ci/go-module-update-go-tool",
            title="go-tool: update Go dependencies",
        ),
        UpdateJob(
            target="rust-tool",
            app="update-rust-crates",
            runner="nix-ci",
            branch="ci/rust-crate-update-rust-tool",
            title="rust-tool: update Rust dependencies",
        ),
        UpdateJob(
            target="registry/image",
            app="update-oci-images",
            runner="nix-ci",
            branch="ci/oci-image-update-registry-image",
            title="registry/image: update container image",
        ),
    )


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        ({"target": "mac.app"}, ["mac.app"]),
        ({"go_target": "go-tool"}, ["go-tool"]),
        ({"rust_target": "rust-tool"}, ["rust-tool"]),
        ({"oci_target": "registry/image"}, ["registry/image"]),
        (
            {
                "target": "mac.app",
                "go_target": "go-tool",
                "rust_target": "rust-tool",
                "oci_target": "registry/image",
            },
            ["mac.app", "go-tool", "rust-tool", "registry/image"],
        ),
    ],
)
def test_selects_requested_kinds(
    inventories: Inventories,
    selection: dict[str, str],
    expected: list[str],
) -> None:
    assert [job.target for job in plan_updates(*inventories, **selection)] == expected


@pytest.mark.parametrize(
    ("selection", "message"),
    [
        ({"target": "missing"}, "No update-packages targets matched: missing"),
        ({"go_target": "missing"}, "No update-go-modules targets matched: missing"),
        ({"rust_target": "missing"}, "No update-rust-crates targets matched: missing"),
        ({"oci_target": "missing"}, "No update-oci-images targets matched: missing"),
    ],
)
def test_unknown_target_fails(
    inventories: Inventories,
    selection: dict[str, str],
    message: str,
) -> None:
    with pytest.raises(UpdateError, match=message):
        plan_updates(*inventories, **selection)


class OciRunner:
    def __init__(self, result: CommandResult) -> None:
        self.result = result

    def run(
        self,
        arguments: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str] | None = None,
        capture: bool = True,
    ) -> CommandResult:
        return self.result


class NoOciRunner:
    def run(
        self,
        arguments: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str] | None = None,
        capture: bool = True,
    ) -> CommandResult:
        raise AssertionError("OCI discovery was not expected")


@pytest.fixture
def repo(tmp_path: Path, inventories: Inventories) -> Path:
    (tmp_path / ".git").mkdir()
    (tmp_path / "flake.nix").touch()
    inventory = tmp_path / "apps/package-updates"
    inventory.mkdir(parents=True)
    (inventory / "targets.json").write_text(inventories[0].model_dump_json())
    (inventory / "go-targets.json").write_text(inventories[1].model_dump_json())
    (inventory / "rust-targets.json").write_text(inventories[2].model_dump_json())
    return tmp_path


def test_cli_emits_matrix_for_all_targets(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runner = OciRunner(CommandResult(returncode=0, stdout=json.dumps(OCI_DATA)))
    assert run_cli([], repo / "apps", runner) == 0
    matrix = json.loads(capsys.readouterr().out)
    assert [job["target"] for job in matrix["include"]] == [
        "linux/package",
        "mac.app",
        "go-tool",
        "rust-tool",
        "registry/image",
    ]
    assert matrix["include"][-1]["branch"] == "ci/oci-image-update-registry-image"


@pytest.mark.parametrize(
    ("arguments", "target"),
    [
        (["--target", "mac.app"], "mac.app"),
        (["--go-target", "go-tool"], "go-tool"),
        (["--rust-target", "rust-tool"], "rust-tool"),
    ],
)
def test_cli_selected_non_oci_target_needs_no_oci_discovery(
    repo: Path, capsys: pytest.CaptureFixture[str], arguments: list[str], target: str
) -> None:
    assert run_cli(arguments, repo, NoOciRunner()) == 0
    matrix = json.loads(capsys.readouterr().out)
    assert [job["target"] for job in matrix["include"]] == [target]


def test_cli_reports_failures(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cli(["--target", "missing"], repo, NoOciRunner()) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "No update-packages targets matched: missing" in output.err

    runner = OciRunner(CommandResult(returncode=1, stderr="evaluation failed"))
    assert run_cli([], repo, runner) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "loading OCI update targets failed: evaluation failed" in output.err

    runner = OciRunner(CommandResult(returncode=0, stdout="not JSON"))
    assert run_cli([], repo, runner) == 1
    assert capsys.readouterr().err
