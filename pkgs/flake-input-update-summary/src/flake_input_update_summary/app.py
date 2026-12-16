import argparse
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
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


class SchemaInfo(BaseModel):
    version: str | None = None


class Schema(SchemaInfo):
    info: SchemaInfo | None = None
    shelfmark: str | None = Field(default=None, alias="x-shelfmark-version")

    def release(self) -> str | None:
        return self.version or (self.info.version if self.info else None) or self.shelfmark


class Baseline(Protocol):
    def read(self, path: Path) -> bytes: ...


class GitHead:
    def read(self, path: Path) -> bytes:
        return subprocess.check_output(["git", "show", f"HEAD:./{path.name}"], cwd=path.parent)


def schema_change(path: Path, baseline: Baseline) -> str:
    service = path.parent.name if path.name == "schema.json" else path.parent.parent.name
    if service == "servarr":
        service = path.stem
    name = "PinePods" if service == "pinepods" else service.capitalize()
    before = Schema.model_validate_json(baseline.read(path)).release()
    after = Schema.model_validate_json(path.read_bytes()).release()
    if before and after and before != after:
        return f"- {name} {before} → {after}"
    return f"- {name}"


class PinResult(BaseModel):
    name: str
    status: str
    error: str | None


class TackReport(BaseModel):
    kind: Literal["tack-update"]
    pins: list[PinResult]


def render_failures(report: TackReport, url: str) -> str:
    lines = ["", "Some inputs failed to update. Successful updates are included above.", ""]
    for pin in report.pins:
        if pin.error is None:
            continue
        # Patch diagnostics can contain Markdown fences of their own.
        longest = max((len(run) for run in re.findall(r"`+", pin.error)), default=0)
        fence = "`" * max(3, longest + 1)
        lines.extend([f"`{pin.name}` stayed pinned.", "", fence, pin.error, fence, ""])
    lines.append(f"[Failed update run]({url})")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a pull request body for flake input updates."
    )
    parser.add_argument("old_lock", type=Path)
    parser.add_argument("new_lock", type=Path)
    parser.add_argument("--trigger", required=True)
    parser.add_argument("--schema", type=Path, action="append", default=[])
    parser.add_argument("--tack-report", type=Path)
    parser.add_argument("--run-url")
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        body = render_body(load_lock(args.old_lock), load_lock(args.new_lock), args.trigger)
        if args.schema:
            baseline = GitHead()
            changes = [schema_change(path, baseline) for path in args.schema]
            body += "\n**Updated settings schemas**\n\n" + "\n".join(changes) + "\n"
        if args.tack_report:
            if not args.run_url:
                parser.error("--tack-report requires --run-url")
            report = TackReport.model_validate_json(args.tack_report.read_bytes())
            body += render_failures(report, args.run_url)
        args.output.write_text(body, encoding="utf-8")
    except (Error, OSError, subprocess.CalledProcessError, ValidationError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
