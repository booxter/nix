from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from zipfile import ZipFile

import pytest
from package_updates.common import CommandResult, SubprocessRunner, UpdateError
from package_updates.go import CommandGoBackend, run_cli
from package_updates.models import ModuleTarget, PackageTarget
from package_updates.module_updates import build_parser, run, update_module
from pydantic import ValidationError


class OfflineRunner(SubprocessRunner):
    def __init__(self, root: Path) -> None:
        self.environment = {
            "GOPROXY": (root / "proxy").as_uri(),
            "GOSUMDB": "off",
            "GOPATH": str(root / "gopath"),
            "GOCACHE": str(root / "cache"),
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


class RecordingHashes:
    def __init__(self, module: Path, *, fail: bool = False) -> None:
        self.module = module
        self.fail = fail
        self.updates: list[tuple[PackageTarget, str, str]] = []

    def update(self, target: PackageTarget) -> None:
        if self.fail:
            raise UpdateError("hash update failed")
        self.updates.append(
            (target, (self.module / "go.mod").read_text(), (self.module / "go.sum").read_text())
        )


def add_release(proxy: Path, module: str, version: str) -> None:
    versions = proxy / module / "@v"
    versions.mkdir(parents=True, exist_ok=True)
    mod = f"module {module}\n\ngo 1.22\n"
    (versions / f"{version}.mod").write_text(mod)
    (versions / f"{version}.info").write_text(
        json.dumps({"Version": version, "Time": "2024-01-01T00:00:00Z"})
    )
    with ZipFile(versions / f"{version}.zip", "w") as archive:
        archive.writestr(f"{module}@{version}/go.mod", mod)
        archive.writestr(f"{module}@{version}/dependency.go", "package dependency\n")


def add_module(proxy: Path, module: str, versions: tuple[str, ...]) -> None:
    for version in versions:
        add_release(proxy, module, version)
    (proxy / module / "@v" / "list").write_text("\n".join(versions) + "\n")


@pytest.fixture
def go_module(tmp_path: Path) -> tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes]:
    go = shutil.which("go")
    assert go is not None, "Go is required for package-updates tests"
    proxy = tmp_path / "proxy"
    add_module(proxy, "example.com/dependency", ("v1.0.0", "v1.1.0"))
    add_module(proxy, "example.com/dependency/v2", ("v2.0.0",))
    add_module(proxy, "example.com/testdependency", ("v1.0.0", "v1.1.0"))
    add_module(proxy, "example.com/unused", ("v1.0.0",))

    module = tmp_path / "module"
    module.mkdir()
    (module / "go.mod").write_text(
        "module example.com/app\n\ngo 1.22\n\nrequire (\n"
        "\texample.com/dependency v1.0.0\n"
        "\texample.com/testdependency v1.0.0\n"
        "\texample.com/unused v1.0.0\n)\n"
    )
    (module / "app.go").write_text('package app\n\nimport _ "example.com/dependency"\n')
    (module / "app_test.go").write_text('package app\n\nimport _ "example.com/testdependency"\n')
    target = ModuleTarget(attr="demo", system="aarch64-darwin", directory="module")
    hashes = RecordingHashes(module)
    backend = CommandGoBackend(tmp_path, OfflineRunner(tmp_path), go, hashes)
    return module, target, backend, hashes


def test_updates_dependencies_tidies_and_refreshes_hash(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes], tmp_path: Path
) -> None:
    module, target, backend, hashes = go_module
    summary = tmp_path / "nested" / "summary.md"
    update_module(target, backend, summary, language="Go")

    mod = (module / "go.mod").read_text()
    sums = (module / "go.sum").read_text()
    assert "example.com/dependency v1.1.0" in mod
    assert "example.com/testdependency v1.1.0" in mod
    assert "example.com/unused" not in mod
    assert "example.com/dependency/v2" not in mod
    assert "example.com/dependency v1.1.0 " in sums
    assert "example.com/testdependency v1.1.0 " in sums
    assert len(hashes.updates) == 1
    hash_target, hash_mod, hash_sums = hashes.updates[0]
    assert (hash_target.attr, hash_target.system) == ("demo", "aarch64-darwin")
    assert (hash_mod, hash_sums) == (mod, sums)
    text = summary.read_text()
    assert text.startswith(
        "Update Go dependencies for `demo`.\n\n| Dependency | Previous | Updated |\n"
    )
    assert "| `example.com/dependency` | `v1.0.0` | `v1.1.0` |" in text
    assert "| `example.com/testdependency` | `v1.0.0` | `v1.1.0` |" in text
    assert "| `example.com/unused` | `v1.0.0` | `—` |" in text

    update_module(target, backend, summary, language="Go")
    assert (module / "go.mod").read_text() == mod
    assert (module / "go.sum").read_text() == sums
    assert hashes.updates[-1][1:] == (mod, sums)
    assert "| `example.com/dependency` |" not in summary.read_text()


def test_go_failure_does_not_write_success_summary(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes], tmp_path: Path
) -> None:
    module, target, backend, hashes = go_module
    (module / "app.go").write_text('package app\n\nimport _ "example.com/missing"\n')
    summary = tmp_path / "summary.md"
    with pytest.raises(UpdateError, match="Go dependency update for demo failed"):
        update_module(target, backend, summary, language="Go")
    assert not summary.exists()
    assert not hashes.updates


def test_updates_packages_available_only_on_the_target_platform(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes], tmp_path: Path
) -> None:
    module, _, backend, hashes = go_module
    (module / "app.go").rename(module / "app_linux.go")
    (module / "app_test.go").rename(module / "app_linux_test.go")
    target = ModuleTarget(attr="demo", system="x86_64-linux", directory="module")

    update_module(target, backend, tmp_path / "summary.md", language="Go")

    assert "example.com/dependency v1.1.0" in (module / "go.mod").read_text()
    assert "example.com/testdependency v1.1.0" in (module / "go.mod").read_text()
    assert hashes.updates[0][0].system == "x86_64-linux"


def test_hash_failure_does_not_write_success_summary(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes], tmp_path: Path
) -> None:
    module, target, backend, _ = go_module
    backend.hashes = RecordingHashes(module, fail=True)
    summary = tmp_path / "summary.md"
    with pytest.raises(UpdateError, match="hash update failed"):
        update_module(target, backend, summary, language="Go")
    assert not summary.exists()


def test_lists_and_selects_targets(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, backend, hashes = go_module
    inventory = tmp_path / "apps/package-updates/go-targets.json"
    inventory.parent.mkdir(parents=True)
    inventory.write_text(
        json.dumps(
            {"targets": [{"attr": "demo", "system": "aarch64-darwin", "directory": "module"}]}
        )
    )
    parser = build_parser("Update dependencies")
    run(parser.parse_args(["--list-targets"]), tmp_path, backend, language="Go")
    assert capsys.readouterr().out == "demo\taarch64-darwin\tmodule\n"

    run(parser.parse_args(["--target", "demo"]), tmp_path, backend, language="Go")
    assert len(hashes.updates) == 1
    assert (tmp_path / "go-update-summary.md").exists()

    with pytest.raises(UpdateError, match="No Go update target matched: missing"):
        run(parser.parse_args(["--target", "missing"]), tmp_path, backend, language="Go")


def test_rejects_invalid_inventory(
    go_module: tuple[Path, ModuleTarget, CommandGoBackend, RecordingHashes], tmp_path: Path
) -> None:
    _, _, backend, _ = go_module
    inventory = tmp_path / "invalid.json"
    inventory.write_text(json.dumps({"targets": [{"attr": "demo"}]}))
    arguments = build_parser("Update dependencies").parse_args(
        ["--targets-file", str(inventory), "--list-targets"]
    )
    with pytest.raises(ValidationError):
        run(arguments, tmp_path, backend, language="Go")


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
    assert "No Go update target matched: missing" in capsys.readouterr().err

    with pytest.raises(SystemExit) as error:
        run_cli([], tmp_path)
    assert error.value.code == 2
