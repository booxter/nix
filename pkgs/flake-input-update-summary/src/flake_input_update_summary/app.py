import argparse
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlparse

from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError, model_validator


class Error(RuntimeError):
    pass


class LockedInput(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True, strict=True)

    type: str
    rev: str | None = None
    ref: str | None = None
    url: str | None = None
    path: str | None = None
    nar_hash: str | None = Field(default=None, alias="narHash")
    host: str | None = None
    owner: str | None = None
    repo: str | None = None


class PinsLock(RootModel[dict[str, LockedInput]]):
    @model_validator(mode="before")
    @classmethod
    def exclude_declared_urls(cls, value: object) -> object:
        # Tack 2 records declared URLs alongside the locked inputs.
        if isinstance(value, dict):
            return {name: entry for name, entry in value.items() if name != "$declared"}
        return value


@dataclass(frozen=True)
class Repository:
    host: str
    owner: str
    name: str


@dataclass(frozen=True)
class Update:
    name: str
    old: LockedInput
    new: LockedInput


def load_lock(path: Path) -> PinsLock:
    try:
        return PinsLock.model_validate_json(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise Error(f"failed to read {path}: {exc}") from exc
    except ValidationError as exc:
        raise Error(f"invalid input lock {path}: {exc}") from exc


def revision(locked: LockedInput) -> str:
    return next(
        (
            value
            for value in (
                locked.rev,
                locked.ref,
                locked.url,
                locked.path,
                locked.nar_hash,
            )
            if value
        ),
        "unknown",
    )


def display_revision(value: str) -> str:
    if len(value) >= 12 and all(character in "0123456789abcdef" for character in value.lower()):
        return value[:7]
    return value


def github_repository(locked: LockedInput) -> Repository | None:
    if locked.type == "github":
        if locked.owner is None or locked.repo is None:
            return None
        return Repository(locked.host or "github.com", locked.owner, locked.repo)

    if locked.url is None:
        return None

    parsed = urlparse(locked.url.removeprefix("git+"))
    if locked.type == "tarball":
        # Channel tarballs retain the nixpkgs commit in the lock's rev field.
        if parsed.hostname == "releases.nixos.org" and parsed.path.startswith(
            ("/nixos/", "/nixpkgs/")
        ):
            return Repository("github.com", "NixOS", "nixpkgs")
        return None

    if locked.type != "git":
        return None

    if parsed.hostname != "github.com":
        return None

    parts = parsed.path.removesuffix(".git").strip("/").split("/")
    if len(parts) != 2:
        return None
    return Repository(parsed.hostname, parts[0], parts[1])


def gitlab_repository(locked: LockedInput) -> Repository | None:
    if locked.type != "gitlab" or locked.owner is None or locked.repo is None:
        return None
    return Repository(locked.host or "gitlab.com", locked.owner, locked.repo)


def compare_url(old: LockedInput, new: LockedInput) -> str | None:
    if old.rev is None or new.rev is None:
        return None

    old_github = github_repository(old)
    new_github = github_repository(new)
    if old_github is not None and old_github == new_github:
        return (
            f"https://{new_github.host}/{quote(new_github.owner)}/"
            f"{quote(new_github.name)}/compare/{quote(old.rev)}...{quote(new.rev)}"
        )

    old_gitlab = gitlab_repository(old)
    new_gitlab = gitlab_repository(new)
    if old_gitlab is not None and old_gitlab == new_gitlab:
        return (
            f"https://{new_gitlab.host}/{quote(new_gitlab.owner)}/"
            f"{quote(new_gitlab.name)}/-/compare/{quote(old.rev)}...{quote(new.rev)}"
        )

    return None


def updated_inputs(old_lock: PinsLock, new_lock: PinsLock) -> list[Update]:
    old_inputs = old_lock.root
    new_inputs = new_lock.root
    return [
        Update(name, old_inputs[name], new_inputs[name])
        for name in sorted(old_inputs.keys() & new_inputs.keys())
        if old_inputs[name] != new_inputs[name]
    ]


def render_body(old_lock: PinsLock, new_lock: PinsLock, trigger: str) -> str:
    updates = updated_inputs(old_lock, new_lock)
    lines = ["Automated update of flake inputs.", ""]

    if updates:
        lines.extend(["| Input | Update | Diff |", "| --- | --- | --- |"])
        for update in updates:
            old_revision = revision(update.old)
            new_revision = revision(update.new)
            comparison = compare_url(update.old, update.new)
            diff = f"[Compare]({comparison})" if comparison else "Unavailable"
            lines.append(
                f"| `{update.name}` | `{display_revision(old_revision)}` → "
                f"`{display_revision(new_revision)}` | {diff} |"
            )
    else:
        lines.append("No flake input revisions changed.")

    lines.extend(["", "Generated by GitHub Actions.", f"Trigger: {trigger}"])
    return "\n".join(lines) + "\n"


class SchemaChange(BaseModel):
    name: str
    before: str | None = None
    after: str | None = None


class Failure(BaseModel):
    name: str
    error: str


class UpdateDetails(BaseModel):
    schemas: list[SchemaChange]
    failures: list[Failure]
    run: str


def render_details(details: UpdateDetails) -> str:
    lines: list[str] = []
    if details.schemas:
        lines.extend(["", "**Updated settings schemas**", ""])
        for change in details.schemas:
            version = ""
            if change.before and change.after and change.before != change.after:
                version = f" {change.before} → {change.after}"
            lines.append(f"- {change.name}{version}")

    if details.failures:
        lines.extend(
            ["", "Some inputs failed to update. Successful updates are included above.", ""]
        )
        for failure in details.failures:
            # Patch diagnostics can contain Markdown fences of their own.
            longest = max((len(run) for run in re.findall(r"`+", failure.error)), default=0)
            fence = "`" * max(3, longest + 1)
            lines.extend([f"`{failure.name}` stayed pinned.", "", fence, failure.error, fence, ""])
        lines.append(f"[Failed update run]({details.run})")

    return "".join(line + "\n" for line in lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a pull request body for flake input updates."
    )
    parser.add_argument("old_lock", type=Path)
    parser.add_argument("new_lock", type=Path)
    parser.add_argument("--trigger", required=True)
    parser.add_argument("--details", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        body = render_body(load_lock(args.old_lock), load_lock(args.new_lock), args.trigger)
        if args.details:
            body += render_details(UpdateDetails.model_validate_json(args.details.read_text()))
        args.output.write_text(body, encoding="utf-8")
    except (Error, OSError, ValidationError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
