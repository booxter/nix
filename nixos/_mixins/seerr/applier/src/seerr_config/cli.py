import argparse
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import httpx
from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError

from .model import ApplyError, Configuration, Object, load_resources
from .reconcile import reconcile


class MainSettingsKey(BaseModel):
    apiKey: SecretStr


class ServerSettings(BaseModel):
    main: MainSettingsKey


class Client:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def get(self, path: str) -> JsonValue:
        response = self.http.get(path)
        response.raise_for_status()
        return TypeAdapter(JsonValue).validate_json(response.content)

    def write(self, method: str, path: str, body: Object) -> None:
        headers = {}
        if token := self.http.cookies.get("XSRF-TOKEN"):
            headers["X-XSRF-TOKEN"] = token
        self.http.request(method, path, json=body, headers=headers).raise_for_status()


def wait_for_server(http: httpx.Client, settings: Path) -> str:
    # The unit is Type=exec. The database migrations and first settings save
    # may still be running when systemd starts the reconciler.
    for attempt in range(60):
        try:
            response = http.get("/status")
            if response.status_code < 500:
                response.raise_for_status()
                return ServerSettings.model_validate_json(
                    settings.read_bytes()
                ).main.apiKey.get_secret_value()
        except (httpx.TransportError, FileNotFoundError):
            pass
        if attempt < 59:
            time.sleep(1)
    raise ApplyError("Seerr did not become ready")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile declared Seerr settings")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--server-settings", required=True, type=Path)
    parser.add_argument("--restart-marker", type=Path)
    parser.add_argument("--check", action="store_true", help="Preview only; exit 2 for drift")
    args = parser.parse_args(argv)
    try:
        resources = load_resources(Path(__file__).with_name("resources.json"))
        directory = os.environ.get("CREDENTIALS_DIRECTORY")
        config = Configuration.load(args.config, resources, Path(directory) if directory else None)
        targets = list(config.targets(resources))
        with httpx.Client(
            base_url=args.url.rstrip("/") + "/api/v1/", timeout=30, trust_env=False
        ) as http:
            key = wait_for_server(http, args.server_settings)
            http.headers["X-Api-Key"] = key
            pending = reconcile(
                Client(http),
                targets,
                check=args.check,
                mark_restart=args.restart_marker.touch if args.restart_marker else lambda: None,
            )
        for label in pending:
            print(label)
        return 2 if args.check and pending else 0
    except httpx.HTTPStatusError as exc:
        print(
            f"Seerr returned HTTP {exc.response.status_code} for "
            f"{exc.request.method} {exc.request.url.path}",
            file=sys.stderr,
        )
    except ApplyError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, KeyError, ValidationError, httpx.TransportError) as exc:
        # Errors from parsers can contain the complete settings or credential.
        print(f"Cannot reconcile Seerr settings ({type(exc).__name__})", file=sys.stderr)
    return 1
