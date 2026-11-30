from __future__ import annotations

import argparse
from pathlib import Path
from typing import Protocol

from package_updates.common import UpdateError
from package_updates.models import ModuleTarget, ModuleTargets


class ModuleBackend(Protocol):
    def update(self, target: ModuleTarget) -> tuple[dict[str, str], dict[str, str]]: ...


def build_parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--targets-file", type=Path)
    parser.add_argument("--list-targets", action="store_true")
    parser.add_argument("--target")
    parser.add_argument("--summary-file", type=Path)
    return parser


def update_module(
    target: ModuleTarget, backend: ModuleBackend, summary_file: Path, *, language: str
) -> None:
    before, after = backend.update(target)
    lines = [
        f"Update {language} dependencies for `{target.attr}`.",
        "",
        "| Dependency | Previous | Updated |",
        "| --- | --- | --- |",
    ]
    for dependency in sorted(before.keys() | after.keys()):
        old = before.get(dependency, "—")
        new = after.get(dependency, "—")
        if old != new:
            lines.append(f"| `{dependency}` | `{old}` | `{new}` |")

    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text("\n".join(lines) + "\n")


def run(
    arguments: argparse.Namespace, repo_root: Path, backend: ModuleBackend, *, language: str
) -> None:
    name = language.lower()
    path = arguments.targets_file or repo_root / f"apps/package-updates/{name}-targets.json"
    targets = ModuleTargets.model_validate_json(path.read_text())
    if arguments.list_targets:
        for target in targets.targets:
            print(f"{target.attr}\t{target.system}\t{target.directory}")
        return

    selected = next((target for target in targets.targets if target.attr == arguments.target), None)
    if selected is None:
        raise UpdateError(f"No {language} update target matched: {arguments.target}")

    summary = arguments.summary_file or repo_root / f"{name}-update-summary.md"
    update_module(selected, backend, summary, language=language)
