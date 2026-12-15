import argparse
import os
import sys
from pathlib import Path

import httpx
from config_reconcile.readiness import NotReady, probe_get, wait_for
from pydantic import JsonValue, TypeAdapter
from ruamel.yaml.error import YAMLError

from .adapter import Form, Manifest, apply, export, preview
from .configuration import load_configuration, yaml_codec


class Client:
    def __init__(self, http: httpx.Client, yaml: Path) -> None:
        self.http = http
        self.yaml = yaml

    def startup(self, route: str, timeout: float) -> httpx.Response:
        # Bazarr generates the API key on its first run.
        auth = load_configuration(self.yaml, yaml_codec()).get("auth", {})
        if not isinstance(auth, dict):
            raise ValueError("Invalid Bazarr authentication settings")
        key = auth.get("apikey")
        if not key:
            raise NotReady("waiting for Bazarr API key")
        if not isinstance(key, str):
            raise ValueError("Invalid Bazarr API key")
        self.http.headers["X-API-KEY"] = key
        return probe_get(self.http, route, timeout)

    def get(self, route: str) -> JsonValue:
        if "X-API-KEY" in self.http.headers:
            response = self.http.get(route).raise_for_status()
        else:
            response = wait_for(lambda timeout: self.startup(route, timeout))
        return TypeAdapter(JsonValue).validate_json(response.content)

    def save(self, form: Form) -> None:
        self.http.post("settings", data=form).raise_for_status()


def load_manifest(path: Path) -> Manifest:
    data = TypeAdapter(dict[str, JsonValue]).validate_json(path.read_bytes())
    secrets = TypeAdapter(dict[str, dict[str, str]]).validate_python(data.pop("secretFiles", {}))
    desired = Manifest.model_validate(data)
    for section, files in secrets.items():
        for name, source in files.items():
            path = Path(source)
            if directory := os.getenv("CREDENTIALS_DIRECTORY"):
                path = Path(directory) / f"{section}.{name}"
            value = path.read_text().rstrip("\n")
            if not value:
                raise ValueError("Empty Bazarr credential")
            desired.settings.setdefault(section, {})[name] = value
    return desired


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--yaml", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--export", action="store_true")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(
            base_url=args.url + "/api/system/",
            timeout=60,
            trust_env=False,
        ) as http:
            api = Client(http, args.yaml)
            if args.export:
                print(export(api).model_dump_json(indent=2, exclude_none=True))
                return 0
            desired = load_manifest(args.config)
            plan = preview(api, desired)
            for field in plan.form:
                print(field)
            if args.check:
                return 2 if plan.form else 0
            apply(api, desired, plan)
            return 0
    except httpx.HTTPStatusError as error:
        print(f"Bazarr returned HTTP {error.response.status_code}", file=sys.stderr)
    except (ValueError, KeyError, TypeError, OSError, httpx.HTTPError, YAMLError) as error:
        # Upstream validation errors and YAML diagnostics can include credentials.
        print(f"Bazarr reconciliation failed ({type(error).__name__})", file=sys.stderr)
    return 1
