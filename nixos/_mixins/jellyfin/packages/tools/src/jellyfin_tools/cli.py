from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from .api import JellyfinApi, JellyfinApiError
from .service import (
    JellyfinServiceError,
    create_backup_artifact,
    maintenance_idle,
    read_secret,
)
from .systemd import PystemdUnitState, UnitState


def check_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check whether Jellyfin is idle for maintenance")
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--unit", default="jellyfin.service")
    return parser


def backup_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create and stage a Jellyfin backup")
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--staging-dir", required=True)
    parser.add_argument("--keep-staging", type=int, default=7)
    parser.add_argument("--keep-source", type=int, default=1)
    return parser


def run_check(
    arguments: Sequence[str],
    unit_state: UnitState,
    *,
    now: datetime,
    stderr: TextIO,
) -> bool:
    args = check_parser().parse_args(arguments)
    if not unit_state.is_active(args.unit):
        return True
    client = JellyfinApi(args.url, read_secret(Path(args.api_key_file)), timeout=5)
    return maintenance_idle(client, args.task, now=now, stderr=stderr)


def run_backup(arguments: Sequence[str]) -> Path:
    args = backup_parser().parse_args(arguments)
    client = JellyfinApi(args.url, read_secret(Path(args.api_key_file)))
    result = create_backup_artifact(
        lambda: client.create_backup().path,
        source_dir=Path(str(args.source_dir)),
        staging_dir=Path(str(args.staging_dir)),
        keep_staging=int(args.keep_staging),
        keep_source=int(args.keep_source),
    )
    return result.destination


def check_main() -> None:
    if not run_check(sys.argv[1:], PystemdUnitState(), now=datetime.now(UTC), stderr=sys.stderr):
        raise SystemExit(75)


def backup_main() -> None:
    try:
        run_backup(sys.argv[1:])
    except (JellyfinApiError, JellyfinServiceError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
