from dataclasses import dataclass, field
from pathlib import Path

import pytest
from prepare_source import main


@dataclass
class FakeNix:
    revision: Path
    roots: dict[Path, Path] = field(default_factory=dict)
    broken: bool = False

    def archive(self, flake: str, link: Path) -> Path:
        self.roots[link] = self.revision
        return self.revision

    def materialize(self, source: Path, link: Path) -> None:
        if self.broken:
            raise OSError("patch failed")
        self.roots[link] = source / "patched-input"


def test_checkout_keeps_its_own_roots(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    nix = FakeNix(tmp_path)
    assert main([], nix=nix) == 0
    assert capsys.readouterr().out.strip() == str(Path.cwd())
    assert nix.roots == {Path.cwd() / ".tack/patched": Path.cwd() / "patched-input"}


def test_archive_keeps_one_revision(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "roots"
    nix = FakeNix(tmp_path / "revision")
    assert main(["github:booxter/nix", "--root", str(root)], nix=nix) == 0
    assert capsys.readouterr().out.strip() == str(nix.revision)
    assert nix.roots == {
        root / "source": nix.revision,
        root / "patched": nix.revision / "patched-input",
    }


def test_archive_requires_explicit_root(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as error:
        main(["github:booxter/nix"], nix=FakeNix(tmp_path))
    assert error.value.code == 2


def test_failed_preparation_publishes_no_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([], nix=FakeNix(tmp_path, broken=True)) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "patch failed" in output.err
