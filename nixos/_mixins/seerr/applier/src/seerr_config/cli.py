import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import httpx
from config_reconcile.readiness import NotReady, probe_get, wait_for
from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError

from .model import ApplyError, Configuration, Object, Target, load_resources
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


def resolve_profiles(targets: Sequence[Target]) -> None:
    for target in targets:
        if target.resource.key != "name":
            continue
        settings = target.desired
        scheme = "https" if settings["useSsl"] else "http"
        url = f"{scheme}://{settings['hostname']}:{settings['port']}{settings.get('baseUrl', '')}"
        with httpx.Client(trust_env=False, timeout=30) as arr:
            response = arr.get(
                f"{url}/api/v3/qualityprofile", headers={"X-Api-Key": str(settings["apiKey"])}
            ).raise_for_status()
        profiles = TypeAdapter(list[Object]).validate_json(response.content)
        matches = [p["id"] for p in profiles if p["name"] == settings["activeProfileName"]]
        if len(matches) != 1:
            raise ApplyError(f"Missing or ambiguous profile for {target.label}")
        settings["activeProfileId"] = matches[0]


def wait_for_server(http: httpx.Client, settings: Path) -> str:
    # The unit is Type=exec. The database migrations and first settings save
    # may still be running when systemd starts the reconciler.
    def probe(timeout: float) -> str:
        probe_get(http, "/status", timeout)
        try:
            data = settings.read_bytes()
        except FileNotFoundError as error:
            raise NotReady("waiting for Seerr settings") from error
        return ServerSettings.model_validate_json(data).main.apiKey.get_secret_value()

    return wait_for(probe)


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
        resolve_profiles(targets)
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
            f"HTTP {exc.response.status_code} for {exc.request.method} {exc.request.url.path}",
            file=sys.stderr,
        )
    except ApplyError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, KeyError, ValidationError, httpx.TransportError) as exc:
        # Errors from parsers can contain the complete settings or credential.
        print(f"Cannot reconcile Seerr settings ({type(exc).__name__})", file=sys.stderr)
    return 1
