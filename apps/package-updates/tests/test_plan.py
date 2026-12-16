from __future__ import annotations

import json
from pathlib import Path

import pytest
from package_updates.common import UpdateError
from package_updates.models import (
    ModuleTarget,
    ModuleTargets,
    PackageTarget,
    PackageTargets,
)
from package_updates.plan import Images, UpdateJob, plan_updates, run_cli

Inventories = tuple[PackageTargets, ModuleTargets, ModuleTargets, Images]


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
        Images.model_validate({"registry/image": {"path": "images/example.nix"}}),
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
            title="packages: update linux/package",
        ),
        UpdateJob(
            target="mac.app",
            app="update-packages",
            runner="nix-ci-darwin",
            title="packages: update mac.app",
        ),
        UpdateJob(
            target="go-tool",
            app="update-go-modules",
            runner="nix-ci-darwin",
            title="go-tool: update Go dependencies",
        ),
        UpdateJob(
            target="rust-tool",
            app="update-rust-crates",
            runner="nix-ci",
            title="rust-tool: update Rust dependencies",
        ),
        UpdateJob(
            target="registry/image",
            app="update-oci-images",
            runner="nix-ci",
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


@pytest.fixture
def repo(tmp_path: Path, inventories: Inventories) -> Path:
    (tmp_path / ".git").mkdir()
    (tmp_path / "flake.nix").touch()
    inventory = tmp_path / "apps/package-updates"
    inventory.mkdir(parents=True)
    (inventory / "targets.json").write_text(inventories[0].model_dump_json())
    (inventory / "go-targets.json").write_text(inventories[1].model_dump_json())
    (inventory / "rust-targets.json").write_text(inventories[2].model_dump_json())
    (inventory / "oci-targets.json").write_text(inventories[3].model_dump_json())
    return tmp_path


def test_cli_emits_matrix_for_all_targets(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cli([], repo / "apps") == 0
    matrix = json.loads(capsys.readouterr().out)
    assert [job["target"] for job in matrix["include"]] == [
        "linux/package",
        "mac.app",
        "go-tool",
        "rust-tool",
        "registry/image",
    ]


@pytest.mark.parametrize(
    ("arguments", "target"),
    [
        (["--target", "mac.app"], "mac.app"),
        (["--go-target", "go-tool"], "go-tool"),
        (["--rust-target", "rust-tool"], "rust-tool"),
    ],
)
def test_cli_selects_requested_target(
    repo: Path, capsys: pytest.CaptureFixture[str], arguments: list[str], target: str
) -> None:
    assert run_cli(arguments, repo) == 0
    matrix = json.loads(capsys.readouterr().out)
    assert [job["target"] for job in matrix["include"]] == [target]


def test_cli_reports_failures(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cli(["--target", "missing"], repo) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "No update-packages targets matched: missing" in output.err

    (repo / "apps/package-updates/oci-targets.json").write_text("not JSON")
    assert run_cli([], repo) == 1
    assert capsys.readouterr().err
