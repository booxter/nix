from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import httpx

from .api import AudiobookshelfError, HttpAudiobookshelfApi
from .bootstrap import provision_key
from .models import MailSettings
from .reconcile import MissingDeviceUser, read_secret, read_settings, reconcile, reconcile_mail
from .systemd import SystemdUnitRestarter, UnitRestarter


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Reconcile Audiobookshelf settings and libraries")
    result.add_argument("--url", required=True)
    result.add_argument("--api-token-credential", required=True)
    result.add_argument("--client-secret-credential", required=True)
    result.add_argument("--mail-credential")
    result.add_argument("--bootstrap-password-credential")
    result.add_argument("--settings-file", required=True)
    result.add_argument("--restart-unit", required=True)
    result.add_argument("--wait-seconds", type=float, default=120.0)
    return result


def credential_path(environment: Mapping[str, str], name: str) -> Path:
    directory = environment.get("CREDENTIALS_DIRECTORY")
    if directory is None:
        raise AudiobookshelfError("CREDENTIALS_DIRECTORY is not set")
    return Path(directory) / name


def client(base_url: str, api_token: str) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        headers={"Authorization": f"Bearer {api_token}"} if api_token else {},
        timeout=httpx.Timeout(30.0, connect=5.0),
        trust_env=False,
    )


def run(
    arguments: Sequence[str],
    environment: Mapping[str, str],
    restarter: UnitRestarter,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> tuple[bool, bool, int]:
    args = parser().parse_args(arguments)
    api_token = read_secret(credential_path(environment, str(args.api_token_credential)))
    client_secret = read_secret(credential_path(environment, str(args.client_secret_credential)))
    settings = read_settings(Path(str(args.settings_file)))
    mail = None
    if args.mail_credential:
        try:
            path = credential_path(environment, args.mail_credential)
            mail = MailSettings.model_validate_json(path.read_bytes())
        except ValueError:
            raise AudiobookshelfError("Invalid Audiobookshelf mail credential") from None

    with client(str(args.url), api_token) as http_client:
        if args.bootstrap_password_credential:
            provision_key(
                http_client,
                key_file=Path(environment["STATE_DIRECTORY"]) / "api-key",
                password=read_secret(
                    credential_path(environment, args.bootstrap_password_credential)
                ),
                timeout=args.wait_seconds,
            )
        api = HttpAudiobookshelfApi(
            http_client, timeout=args.wait_seconds, clock=clock, sleep=sleep
        )
        result = reconcile(
            api,
            settings,
            client_secret,
            restarter,
            str(args.restart_unit),
        )
        if mail is not None:
            changed = reconcile_mail(api, mail)
            print("Audiobookshelf mail settings " + ("updated" if changed else "unchanged"))
        return result


def main() -> None:
    try:
        oidc_changed, settings_changed, libraries_changed = run(
            sys.argv[1:],
            os.environ,
            SystemdUnitRestarter(),
            clock=time.monotonic,
            sleep=time.sleep,
        )
    except MissingDeviceUser as error:
        print(error, file=sys.stderr)
        raise SystemExit(os.EX_TEMPFAIL) from error
    except AudiobookshelfError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
    print(
        "Audiobookshelf reconciliation complete: "
        f"OIDC={'updated' if oidc_changed else 'unchanged'}, "
        f"settings={'updated' if settings_changed else 'unchanged'}, "
        f"libraries={libraries_changed} updated."
    )
