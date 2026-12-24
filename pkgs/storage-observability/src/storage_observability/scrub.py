"""Publish Btrfs scrub progress and keep completion history across restarts."""

import argparse
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from atomic_file_writes import write_text_atomic
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from pydantic import BaseModel, Field


class Scrub(BaseModel):
    uuid: UUID
    status: Literal["running", "finished", "interrupted", "aborted", "never"]
    data_bytes_scrubbed: int = Field(ge=0)
    tree_bytes_scrubbed: int = Field(ge=0)
    corrected_errors: int = Field(ge=0)
    uncorrectable_errors: int = Field(ge=0)
    unverified_errors: int = Field(ge=0)
    total: int = Field(ge=0)


class History(BaseModel):
    since: float
    last_success: float = 0


class StatusSource(Protocol):
    def status(self, mount: str, option: str) -> str: ...


class Btrfs:
    def status(self, mount: str, option: str) -> str:
        return subprocess.run(
            ["btrfs", "scrub", "status", option, mount],
            env={**os.environ, "LC_ALL": "C"},
            check=True,
            stdout=subprocess.PIPE,
            text=True,
            timeout=30,
        ).stdout


def fields(output: str) -> dict[str, str]:
    result = {}
    for line in output.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            result[key.strip()] = value.strip()
    return result


def read_scrub(source: StatusSource, mount: str) -> Scrub:
    # --raw reports the filesystem size, -R exposes exact bytes and error counters.
    summary = fields(source.status(mount, "--raw"))
    raw = source.status(mount, "-R")
    counters = fields(raw)
    if summary.get("UUID") != counters.get("UUID"):
        raise ValueError(f"filesystem changed while sampling {mount}")
    if "no stats available" in raw:
        counters["Status"] = "never"
    return Scrub.model_validate(
        {
            **counters,
            "uuid": counters.get("UUID"),
            "status": counters.get("Status"),
            "total": summary.get("Total to scrub"),
        }
    )


@dataclass(frozen=True)
class ScrubExporter:
    source: StatusSource
    status_dir: Path = Path("/var/lib/btrfs")

    def history(self, directory: Path, scrub: Scrub, now: float) -> History:
        path = directory / f"{scrub.uuid}.json"
        try:
            previous = path.read_text()
        except FileNotFoundError:
            previous = None
        history = History(since=now) if previous is None else History.model_validate_json(previous)

        # The final status record survives reboot but is replaced by the next scrub.
        # Its mtime includes pauses that the cumulative active duration omits.
        if scrub.status == "finished" and not (
            scrub.uncorrectable_errors or scrub.unverified_errors
        ):
            record = self.status_dir / f"scrub.status.{scrub.uuid}"
            history.last_success = record.stat().st_mtime

        updated = history.model_dump_json()
        if updated != previous:
            write_text_atomic(path, updated)
        return history

    def run(self, mounts: Sequence[str], output: Path, now: float) -> None:
        registry = CollectorRegistry()

        def gauge(name: str, help_text: str, *labels: str) -> Gauge:
            return Gauge(
                f"host_observability_btrfs_scrub_{name}",
                help_text,
                ("mountpoint", *labels),
                registry=registry,
            )

        state = gauge("status", "Current scrub state.", "status")
        processed = gauge("bytes_scrubbed", "Data and metadata bytes checked in this scrub.")
        total = gauge("bytes_to_scrub", "Estimated bytes to check on the filesystem.")
        errors = gauge("errors", "Errors reported for this scrub.", "type")
        success = gauge(
            "last_success_timestamp_seconds", "Last successful completion, zero if unknown."
        )
        since = gauge("monitored_since_timestamp_seconds", "First observation of this filesystem.")
        collected = gauge(
            "collected_timestamp_seconds", "Time of the last successful status query."
        )

        for mount in mounts:
            scrub = read_scrub(self.source, mount)
            history = self.history(output.parent, scrub, now)
            state.labels(mount, scrub.status).set(1)
            processed.labels(mount).set(scrub.data_bytes_scrubbed + scrub.tree_bytes_scrubbed)
            total.labels(mount).set(scrub.total)
            errors.labels(mount, "corrected").set(scrub.corrected_errors)
            errors.labels(mount, "uncorrectable").set(scrub.uncorrectable_errors)
            errors.labels(mount, "unverified").set(scrub.unverified_errors)
            success.labels(mount).set(history.last_success)
            since.labels(mount).set(history.since)
            collected.labels(mount).set(now)

        write_text_atomic(output, generate_latest(registry).decode(), mode=0o644)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export Btrfs scrub metrics.")
    parser.add_argument("--output-file", required=True, type=Path)
    parser.add_argument("mounts", nargs="+")
    args = parser.parse_args(argv)
    try:
        ScrubExporter(Btrfs()).run(args.mounts, args.output_file, time.time())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"storage-btrfs-metrics: {error}", file=sys.stderr)
        return 1
    return 0
