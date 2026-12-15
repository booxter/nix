import argparse
import os
from pathlib import Path

import httpx
import jsonschema
from config_reconcile import Object
from config_reconcile.readiness import ready_get
from pydantic import TypeAdapter

from .reconcile import Config, ConfigError, reconcile


class HttpApi:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def get(self, path: str) -> Object:
        response = self.client.get(path).raise_for_status()
        return TypeAdapter(Object).validate_json(response.content)

    def write(self, method: str, path: str, payload: Object) -> None:
        self.client.request(method, path, json=payload).raise_for_status()


def credential(directory: Path, name: str) -> str:
    value = (directory / name).read_text().strip()
    if not value:
        raise ConfigError(f"Empty Aurral credential: {name}")
    return value


def run(url: str, path: Path, credentials: Path) -> None:
    try:
        config = Config.model_validate_json(path.read_bytes())
        with httpx.Client(
            base_url=url,
            headers={"X-Api-Key": credential(credentials, "api-key")},
            trust_env=False,
            timeout=30,
        ) as client:
            ready_get(client, "/health/live")
            reconcile(
                HttpApi(client),
                config,
                credential(credentials, "ticketmaster"),
                credential(credentials, "lidarr"),
            )
    except ConfigError as error:
        raise SystemExit(str(error)) from None
    except httpx.HTTPStatusError as error:
        raise SystemExit(
            f"Aurral {error.request.url.path}: HTTP {error.response.status_code}"
        ) from None
    except (ValueError, OSError, httpx.HTTPError, jsonschema.ValidationError) as error:
        # API responses and validation inputs can contain credentials.
        raise SystemExit(f"Aurral configuration failed ({type(error).__name__})") from None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    run(args.url, args.config, Path(os.environ["CREDENTIALS_DIRECTORY"]))
