from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol, TextIO

from atomic_file_writes import atomic_path, write_text_atomic
from natsort import natsorted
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
    ImageConfig,
    OciPin,
    OciPins,
    OciTarget,
    OciTargets,
    PrefetchedFile,
    PrefetchedImage,
    SkopeoTags,
)
from package_updates.summary import (
    change_text,
    compare_from_changelogs,
    compare_from_sources,
    markdown_link,
)
from pydantic import ValidationError

SUMMARY_HEADER = """Automated OCI image tag update.

OCI images were prefetched for linux/amd64 and pinned as Nix fixed-output
archives. Normal CI is expected to validate whether the updated image still
works with the managed service.

| Target | Image | Tag | Digest | Nix hash | Changelog | Diff |
| --- | --- | --- | --- | --- | --- | --- |
"""
SOURCE_LABEL = "org.opencontainers.image.source"
REVISION_LABEL = "org.opencontainers.image.revision"
TARGETS_PATH = Path("apps/package-updates/oci-targets.nix")
RENDER_EXPRESSION = """
let
  flake = builtins.getFlake (builtins.getEnv "OCI_IMAGE_REPO_ROOT");
  pin = builtins.fromJSON (builtins.readFile (builtins.getEnv "OCI_IMAGE_PIN_JSON"));
in
flake.lib.inputs.nixpkgs.lib.generators.toPretty { } pin
"""


class OciBackend(Protocol):
    def list_tags(self, image: str) -> tuple[str, ...]: ...

    def prefetch(self, image: str, tag: str) -> PrefetchedImage: ...

    def labels(self, image: str, tag: str, digest: str) -> dict[str, str]: ...


class OciPinStore(Protocol):
    def load(self) -> OciPins: ...

    def save(self, name: str, pin: OciPin) -> None: ...


@dataclass(frozen=True)
class OpenApiGenerator:
    fetch: Callable[[str], PrefetchedFile]
    runner: Runner

    def generate(self, directory: Path, tag: str, url: str) -> tuple[str, str]:
        source = self.fetch(url.replace("{tag}", tag))
        schema = checked(
            self.runner.run(
                ["jq", "-eS", "--arg", "tag", tag, "-f", "schema.jq", source.store_path],
                cwd=directory,
            ),
            f"OpenAPI schema generation for {directory.name} {tag}",
        )
        return source.hash, schema


class NixModuleOciPinStore:
    def __init__(
        self, repo_root: Path, nix: str, runner: Runner, schemas: OpenApiGenerator
    ) -> None:
        self.repo_root = repo_root
        self.nix = nix
        self.runner = runner
        self.schemas = schemas
        self.targets: dict[str, OciTarget] = {}

    def load(self) -> OciPins:
        output = checked(
            self.runner.run(
                [self.nix, "eval", "--json", "--file", str(TARGETS_PATH)],
                cwd=self.repo_root,
            ),
            "OCI image target lookup",
        )
        targets = OciTargets.model_validate_json(output)
        self.targets = targets.root
        return targets.editable()

    def save(self, name: str, pin: OciPin) -> None:
        target = self.targets.get(name)
        if target is None:
            raise UpdateError(f"OCI image target has no module path: {name}")
        path = self.repo_root / target.path
        schema = None
        if pin.openapi is not None and pin.tag != target.tag:
            pin.openapi.hash, schema = self.schemas.generate(path.parent, pin.tag, pin.openapi.url)

        # Prepare both outputs before publishing the new image pin.
        rendered = self.render(pin)
        with atomic_path(path, create_mode=0o644) as staged:
            staged.write_text(rendered)
            if schema is not None:
                write_text_atomic(path.with_name("schema.json"), schema, create_mode=0o644)

    def render(self, pin: OciPin) -> str:
        with NamedTemporaryFile(
            mode="w",
            prefix="oci-image-pins-",
            suffix=".json",
            encoding="utf-8",
            delete=False,
        ) as temporary:
            json.dump(pin.model_dump(mode="json", by_alias=True, exclude_none=True), temporary)
            temporary_path = Path(temporary.name)
        try:
            output = checked(
                self.runner.run(
                    [
                        self.nix,
                        "eval",
                        "--impure",
                        "--raw",
                        "--expr",
                        RENDER_EXPRESSION,
                    ],
                    cwd=self.repo_root,
                    environment={
                        "OCI_IMAGE_PIN_JSON": str(temporary_path),
                        "OCI_IMAGE_REPO_ROOT": str(self.repo_root),
                    },
                ),
                "OCI image module rendering",
            )
        finally:
            temporary_path.unlink()
        return output.rstrip() + "\n"


class CommandOciBackend:
    def __init__(self, repo_root: Path, tools: ToolPaths, runner: Runner) -> None:
        self.repo_root = repo_root
        self.tools = tools
        self.runner = runner

    def prefetch_file(self, url: str) -> PrefetchedFile:
        output = checked(
            self.runner.run(
                [self.tools.nix, "store", "prefetch-file", "--json", url], cwd=self.repo_root
            ),
            f"OpenAPI prefetch for {url}",
        )
        return PrefetchedFile.model_validate_json(output)

    def list_tags(self, image: str) -> tuple[str, ...]:
        output = checked(
            self.runner.run(
                [self.tools.skopeo, "list-tags", f"docker://{image}"],
                cwd=self.repo_root,
            ),
            f"registry tag lookup for {image}",
        )
        return SkopeoTags.model_validate_json(output).tags

    def prefetch(self, image: str, tag: str) -> PrefetchedImage:
        output = checked(
            self.runner.run(
                [
                    self.tools.nix_prefetch_docker,
                    "--json",
                    "--quiet",
                    "--os",
                    "linux",
                    "--arch",
                    "amd64",
                    "--image-name",
                    image,
                    "--image-tag",
                    tag,
                    "--final-image-name",
                    image,
                    "--final-image-tag",
                    tag,
                ],
                cwd=self.repo_root,
            ),
            f"prefetch for {image}:{tag}",
        )
        return PrefetchedImage.model_validate_json(output)

    def labels(self, image: str, tag: str, digest: str) -> dict[str, str]:
        reference = f"docker://{image}@{digest}" if digest else f"docker://{image}:{tag}"
        result = self.runner.run(
            [self.tools.skopeo, "inspect", "--config", reference],
            cwd=self.repo_root,
        )
        if result.returncode != 0:
            return {}
        return ImageConfig.model_validate_json(result.stdout).merged_labels()


def selected_pins(
    pins: OciPins,
    target_filter: str | None,
) -> tuple[tuple[str, OciPin], ...]:
    selected = tuple(
        (name, pin.model_copy(deep=True))
        for name, pin in pins.root.items()
        if target_filter is None or name == target_filter
    )
    if not selected:
        raise UpdateError("No OCI image targets matched.")
    return selected


def latest_tag(image: str, pattern: str, tags: Sequence[str]) -> str:
    try:
        expression = re.compile(pattern)
    except re.error as error:
        raise UpdateError(f"Invalid tag regex for {image}: {pattern}: {error}") from error
    matching = [tag for tag in tags if expression.search(tag)]
    if not matching:
        raise UpdateError(f"No tags for {image} matched regex: {pattern}")
    return natsorted(matching)[-1]


def changelog_for(template: str, tag: str) -> str:
    return template.replace("{tag}", tag)


def image_diff_url(
    backend: OciBackend,
    image: str,
    old: OciPin,
    new_tag: str,
    new_digest: str,
) -> str | None:
    if old.tag == new_tag:
        return None
    old_labels = backend.labels(image, old.tag, old.digest)
    new_labels = backend.labels(image, new_tag, new_digest)
    return compare_from_sources(
        old_labels.get(SOURCE_LABEL, ""),
        old_labels.get(REVISION_LABEL, ""),
        new_labels.get(SOURCE_LABEL, ""),
        new_labels.get(REVISION_LABEL, ""),
    ) or compare_from_changelogs(
        changelog_for(old.changelog, old.tag),
        changelog_for(old.changelog, new_tag),
    )


def summary_row(
    name: str,
    old: OciPin,
    new_tag: str,
    new_digest: str,
    new_hash: str,
    comparison: str | None,
) -> str:
    changelog = changelog_for(old.changelog, new_tag)
    return (
        f"| `{name}` | `{old.image}` | `{change_text(old.tag, new_tag)}` | "
        f"`{change_text(old.digest, new_digest)}` | "
        f"`{change_text(old.hash, new_hash)}` | {markdown_link('link', changelog)} | "
        f"{markdown_link('compare', comparison)} |\n"
    )


def update_oci_images(
    pins: OciPins,
    selected: Sequence[tuple[str, OciPin]],
    pin_store: OciPinStore,
    summary_file: Path,
    backend: OciBackend,
    stdout: TextIO,
) -> None:
    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text(SUMMARY_HEADER)
    with summary_file.open("a") as summary:
        for name, old in selected:
            print(f"::group::Updating OCI image {name}", file=stdout)
            print(f"image: {old.image}", file=stdout)
            print(f"old tag: {old.tag}", file=stdout)
            print(f"tag regex: {old.tag_regex}", file=stdout)
            new_tag = latest_tag(old.image, old.tag_regex, backend.list_tags(old.image))
            print(f"new tag: {new_tag}", file=stdout)
            prefetched = backend.prefetch(old.image, new_tag)
            print(f"new digest: {prefetched.image_digest}", file=stdout)
            print(f"new hash: {prefetched.hash}", file=stdout)
            comparison = image_diff_url(
                backend,
                old.image,
                old,
                new_tag,
                prefetched.image_digest,
            )
            current = pins.root[name]
            current.tag = new_tag
            current.digest = prefetched.image_digest
            current.hash = prefetched.hash
            if current.model_dump() != old.model_dump():
                pin_store.save(name, current)
            print("::endgroup::", file=stdout)
            summary.write(
                summary_row(
                    name,
                    old,
                    new_tag,
                    prefetched.image_digest,
                    prefetched.hash,
                    comparison,
                )
            )
        summary.write("\nGenerated by GitHub Actions.\n")
    print(f"Wrote OCI image update summary: {summary_file}", file=stdout)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("Update pinned OCI image tags from the registry and write a Markdown summary.")
    )
    parser.add_argument("--summary-file", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--list-targets", action="store_true")
    return parser


def main(cli_arguments: Sequence[str] | None = None) -> int:
    return run(cli_arguments)


def run(
    cli_arguments: Sequence[str] | None = None,
    *,
    cwd: Path | None = None,
    runner: Runner | None = None,
    tools: ToolPaths | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    arguments = build_parser().parse_args(cli_arguments)
    command_runner = runner or SubprocessRunner()
    command_tools = tools or ToolPaths.from_environment()
    command_stdout = stdout or sys.stdout
    command_stderr = stderr or sys.stderr
    try:
        repo_root = find_repo_root(cwd or Path.cwd())
        backend = CommandOciBackend(repo_root, command_tools, command_runner)
        schemas = OpenApiGenerator(backend.prefetch_file, command_runner)
        pin_store = NixModuleOciPinStore(repo_root, command_tools.nix, command_runner, schemas)
        pins = pin_store.load()
        if arguments.list_targets:
            for name, pin in pins.root.items():
                print(f"{name}\t{pin.image}:{pin.tag}", file=command_stdout)
            return 0
        summary_file = arguments.summary_file or Path(
            os.environ.get(
                "OCI_IMAGE_UPDATE_SUMMARY_FILE",
                repo_root / "oci-image-update-summary.md",
            )
        )
        selected = selected_pins(pins, arguments.target)
        update_oci_images(
            pins,
            selected,
            pin_store,
            summary_file,
            backend,
            command_stdout,
        )
    except (OSError, UpdateError, ValidationError) as error:
        return print_error(error, command_stderr)
    return 0
