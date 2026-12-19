from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from .auth import clear_overrides, render_authentication
from .backup import create_backup


def auth_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render WatchState authentication")
    parser.add_argument("--system-user", required=True)
    parser.add_argument("--password-file", required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--system-secret-file", type=Path, required=True)
    parser.add_argument("--output", required=True)
    return parser


def backup_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create a WatchState backup archive")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--staging-dir", required=True)
    parser.add_argument("--keep", type=int, default=7)
    return parser


def run_auth(arguments: Sequence[str]) -> None:
    args = auth_parser().parse_args(arguments)
    render_authentication(
        system_user=str(args.system_user),
        password_file=Path(str(args.password_file)),
        api_key_file=args.api_key_file,
        system_secret_file=args.system_secret_file,
        output=Path(str(args.output)),
    )


def run_backup(
    arguments: Sequence[str],
    *,
    now: Callable[[], datetime],
) -> Path:
    args = backup_parser().parse_args(arguments)
    result = create_backup(
        data_dir=Path(str(args.data_dir)),
        staging_dir=Path(str(args.staging_dir)),
        keep=int(args.keep),
        now=now,
    )
    return result.archive


def clear_main() -> None:
    clear_overrides(Path(sys.argv[1]))


def auth_main() -> None:
    run_auth(sys.argv[1:])


def backup_main() -> None:
    run_backup(sys.argv[1:], now=lambda: datetime.now(UTC))
