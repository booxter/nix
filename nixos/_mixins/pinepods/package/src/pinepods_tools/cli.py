from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

from .api import PinepodsApi, PinepodsApiError
from .credentials import prepare_key
from .generated import CreateFirstAdminRequest
from .service import (
    PinepodsServiceError,
    bootstrap_admin,
    read_secret,
)
from .settings import HttpSettingsApi, ServerSettings, reconcile


def bootstrap_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bootstrap the first PinePods administrator")
    parser.add_argument("--url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--full-name", required=True)
    parser.add_argument("--email-file", required=True)
    parser.add_argument("--password-file", required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--generated-key-file", type=Path, required=True)
    parser.add_argument("--active-key-file", type=Path, required=True)
    parser.add_argument("--wait-seconds", type=float, default=240)
    return parser


def api_client(base_url: str) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        timeout=httpx.Timeout(30.0, connect=5.0),
        trust_env=False,
    )


def run_bootstrap(
    arguments: Sequence[str],
    *,
    sleep: Callable[[float], None],
) -> int | None:
    args = bootstrap_parser().parse_args(arguments)
    request = CreateFirstAdminRequest(
        username=str(args.username),
        fullname=str(args.full_name),
        email=read_secret(Path(str(args.email_file))),
        password=read_secret(Path(str(args.password_file))),
    )
    with api_client(str(args.url)) as client:
        user_id = bootstrap_admin(
            PinepodsApi(client),
            request,
            timeout=args.wait_seconds,
            sleep=sleep,
        )
        prepare_key(
            client,
            request,
            read_secret(args.api_key_file),
            args.generated_key_file,
            args.active_key_file,
        )
        return user_id


def settings_main() -> None:
    parser = argparse.ArgumentParser(description="Apply PinePods server settings")
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument("--settings-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        settings = ServerSettings.model_validate_json(args.settings_file.read_bytes())
        with api_client(args.url) as client:
            changed = reconcile(HttpSettingsApi(client, read_secret(args.api_key_file)), settings)
    except (PinepodsApiError, ValueError, OSError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
    print("PinePods server settings " + ("updated" if changed else "unchanged"))


def bootstrap_main() -> None:
    try:
        user_id = run_bootstrap(sys.argv[1:], sleep=time.sleep)
    except (PinepodsApiError, PinepodsServiceError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
    if user_id is None:
        print("PinePods already has an administrator")
    else:
        print(f"Created the initial PinePods administrator (user ID {user_id})")
