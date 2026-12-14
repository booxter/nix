import argparse
import sys
from pathlib import Path

import httpx
from config_reconcile import Object
from config_reconcile.readiness import probe_get, wait_for
from pydantic import BaseModel, Field, ValidationError

from .api import Api, Client
from .libraries import Library, reconcile_libraries
from .plugins import Plugin, reconcile_plugins
from .settings import reconcile_settings
from .users import User, reconcile_users


class Manifest(BaseModel):
    settings: dict[str, Object]
    libraries: list[Library] = Field(default_factory=list)
    users: dict[str, User] = Field(default_factory=dict)
    plugins: list[Plugin] = Field(default_factory=list)


def reconcile(api: Api, config: Manifest, *, check: bool) -> list[str]:
    pending = reconcile_settings(api, config.settings, check=check)
    pending.extend(reconcile_plugins(api, config.plugins, check=check))
    libraries = reconcile_libraries(api, config.libraries, check=check)
    pending.extend(libraries)
    # A preview cannot resolve IDs for libraries that do not yet exist.
    if not (check and libraries):
        pending.extend(reconcile_users(api, config.users, check=check))
    return pending


def wait_for_server(http: httpx.Client) -> None:
    # The startup listener answers public status requests before handing the
    # port to the main server. Wait for an authenticated API route instead.
    wait_for(lambda timeout: probe_get(http, "/System/Configuration", timeout, retry_missing=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--api-key", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8096")
    args = parser.parse_args(argv)
    try:
        config = Manifest.model_validate_json(args.config.read_bytes())
        for user in config.users.values():
            user.passwordFile = args.api_key.parent / user.passwordFile
        token = args.api_key.read_text().strip()
        with httpx.Client(
            base_url=args.url,
            headers={"Authorization": f'MediaBrowser Token="{token}"'},
            timeout=60,
            trust_env=False,
        ) as http:
            wait_for_server(http)
            pending = reconcile(Client(http), config, check=args.check)
    except ValidationError:
        print("Invalid Jellyfin configuration or API response", file=sys.stderr)
        return 1
    except (ValueError, OSError, httpx.HTTPError) as error:
        print(error, file=sys.stderr)
        return 1

    for label in pending:
        print(label)
    return 2 if args.check and pending else 0
