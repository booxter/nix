"""Root patched inputs for a checkout or a single archived flake revision."""

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class Nix(Protocol):
    def archive(self, flake: str, link: Path) -> Path: ...

    def materialize(self, source: Path, link: Path) -> None: ...


class NativeNix:
    def archive(self, flake: str, link: Path) -> Path:
        result = subprocess.run(
            ["nix", "flake", "archive", "--json", "--refresh", "--", flake],
            check=True,
            stdout=subprocess.PIPE,
        )
        match json.loads(result.stdout):
            case {"path": str(path)} if Path(path).is_absolute():
                source = Path(path)
            case _:
                raise ValueError("nix flake archive returned no absolute source path")

        subprocess.run(
            ["nix-store", "--realise", source, "--add-root", link],
            check=True,
            stdout=sys.stderr,
        )
        return source

    def materialize(self, source: Path, link: Path) -> None:
        subprocess.run(
            ["nix-build", source / ".tack", "-A", "_patched", "-o", link],
            check=True,
            stdout=sys.stderr,
        )


def main(argv: Sequence[str] | None = None, *, nix: Nix | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flake", nargs="?", help="Archive this flake instead of using the checkout")
    parser.add_argument("--root", type=Path, help="Directory for GC roots (required for a flake)")
    args = parser.parse_args(argv)
    if args.flake and not args.root:
        parser.error("an archived flake requires --root")

    client = nix or NativeNix()
    source = Path.cwd()
    root = args.root or source / ".tack"
    try:
        if args.root:
            root.mkdir(parents=True, exist_ok=True)
        if args.flake:
            source = client.archive(args.flake, root / "source")
        client.materialize(source, root / "patched")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"prepare-source: {error}", file=sys.stderr)
        return 1

    print(source)
    return 0
