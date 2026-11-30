from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
import tomli_w
from package_updates.common import CommandResult, SubprocessRunner, UpdateError, checked
from package_updates.models import ModuleTarget
from package_updates.module_updates import update_module
from package_updates.rust import CommandCargoBackend, lock_versions, run_cli


class OfflineRunner(SubprocessRunner):
    def __init__(self, root: Path) -> None:
        self.environment = {
            "CARGO_HOME": str(root / "cargo-home"),
            "CARGO_NET_OFFLINE": "true",
        }

    def run(
        self,
        arguments: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str] | None = None,
        capture: bool = True,
    ) -> CommandResult:
        return super().run(
            arguments,
            cwd=cwd,
            environment=self.environment | dict(environment or {}),
            capture=capture,
        )


def add_release(registry: Path, name: str, version: str, *, rust_version: str = "") -> None:
    crate = registry / f"{name}-{version}"
    (crate / "src").mkdir(parents=True)
    package = {"name": name, "version": version, "edition": "2021"}
    if rust_version:
        package["rust-version"] = rust_version
    (crate / "Cargo.toml").write_text(tomli_w.dumps({"package": package}))
    (crate / "src/lib.rs").write_text("")
    (crate / ".cargo-checksum.json").write_text(json.dumps({"files": {}, "package": None}))


@pytest.fixture
def rust_module(tmp_path: Path) -> tuple[Path, ModuleTarget, CommandCargoBackend]:
    cargo = shutil.which("cargo")
    rustc = shutil.which("rustc")
    assert cargo is not None and rustc is not None, "Cargo and rustc are required"
    registry = tmp_path / "registry"
    for name, version in (
        ("dependency", "1.0.0"),
        ("testdependency", "1.0.0"),
        ("pinned", "1.0.0"),
        ("multi", "1.0.0"),
        ("multi", "2.0.0"),
    ):
        add_release(registry, name, version)

    module = tmp_path / "module"
    (module / ".cargo").mkdir(parents=True)
    (module / "src").mkdir()
    (module / ".cargo/config.toml").write_text(
        tomli_w.dumps(
            {
                "source": {
                    "crates-io": {"replace-with": "local"},
                    "local": {"directory": str(registry)},
                }
            }
        )
    )
    (module / "Cargo.toml").write_text(
        tomli_w.dumps(
            {
                "package": {"name": "app", "version": "0.1.0", "edition": "2021"},
                "dependencies": {
                    "dependency": "1",
                    "pinned": "=1.0.0",
                    "multi_old": {"package": "multi", "version": "=1.0.0"},
                    "multi_new": {"package": "multi", "version": "2"},
                },
                "dev-dependencies": {"testdependency": "1"},
            }
        )
    )
    (module / "src/lib.rs").write_text("")
    runner = OfflineRunner(tmp_path)
    checked(runner.run([cargo, "generate-lockfile"], cwd=module), "Generate lockfile")

    for name, version in (
        ("dependency", "1.1.0"),
        ("testdependency", "1.1.0"),
        ("pinned", "1.1.0"),
        ("multi", "2.1.0"),
    ):
        add_release(registry, name, version)
    add_release(registry, "dependency", "1.2.0", rust_version="1.999")
    target = ModuleTarget(attr="demo", system="aarch64-darwin", directory="module")
    return module, target, CommandCargoBackend(tmp_path, runner, cargo, rustc)


def test_updates_compatible_dependencies_and_preserves_manifest(
    rust_module: tuple[Path, ModuleTarget, CommandCargoBackend], tmp_path: Path
) -> None:
    module, target, backend = rust_module
    manifest = (module / "Cargo.toml").read_text()
    summary = tmp_path / "nested/summary.md"
    update_module(target, backend, summary, language="Rust")

    versions = lock_versions(module / "Cargo.lock")
    assert versions["dependency"] == "1.1.0"
    assert versions["testdependency"] == "1.1.0"
    assert versions["pinned"] == "1.0.0"
    assert versions["multi"] == "1.0.0, 2.1.0"
    assert (module / "Cargo.toml").read_text() == manifest
    text = summary.read_text()
    assert "| `dependency` | `1.0.0` | `1.1.0` |" in text
    assert "| `testdependency` | `1.0.0` | `1.1.0` |" in text
    assert "| `multi` | `1.0.0, 2.0.0` | `1.0.0, 2.1.0` |" in text
    assert "| `pinned` |" not in text

    lockfile = (module / "Cargo.lock").read_text()
    update_module(target, backend, summary, language="Rust")
    assert (module / "Cargo.lock").read_text() == lockfile
    assert (module / "Cargo.toml").read_text() == manifest
    assert "| `dependency` |" not in summary.read_text()


def test_cargo_failure_does_not_write_summary(
    rust_module: tuple[Path, ModuleTarget, CommandCargoBackend], tmp_path: Path
) -> None:
    module, target, backend = rust_module
    (module / "Cargo.toml").write_text("invalid manifest")
    summary = tmp_path / "summary.md"
    with pytest.raises(UpdateError, match="Rust dependency update for demo failed"):
        update_module(target, backend, summary, language="Rust")
    assert not summary.exists()


def test_cli_lists_targets_and_reports_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "flake.nix").touch()
    inventory = tmp_path / "targets.json"
    inventory.write_text(
        json.dumps({"targets": [{"attr": "demo", "system": "x86_64-linux", "directory": "module"}]})
    )
    arguments = ["--targets-file", str(inventory)]
    assert run_cli([*arguments, "--list-targets"], tmp_path) == 0
    assert capsys.readouterr().out == "demo\tx86_64-linux\tmodule\n"
    assert run_cli([*arguments, "--target", "missing"], tmp_path) == 1
    assert "No Rust update target matched: missing" in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        run_cli([], tmp_path)
    assert error.value.code == 2
