import argparse
import hashlib
import hmac
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from typing import Any, Protocol

import jsonschema
from pydantic import JsonValue, TypeAdapter, ValidationError

from .api import ApiError, Client
from .models import Config, Fields, Settings


class Api(Protocol):
    def get_settings(self) -> Fields: ...

    def update(self, tab: str, values: dict[str, JsonValue]) -> set[str]: ...


class ApplyError(Exception):
    pass


def read_config(path: Path, schema: dict[str, Any] | None = None) -> Settings:
    try:
        config = Config.model_validate_json(path.read_text())
        settings = config.settings
        for tab, values in settings.items():
            for key in values:
                field_schema = (
                    (schema or {})
                    .get("properties", {})
                    .get(tab, {})
                    .get("properties", {})
                    .get(key, {})
                )
                if field_schema.get("x-shelfmark-secret", False):
                    raise ApplyError(f"Secret must use a runtime file: {tab}.{key}")
        for tab, entries in config.secretFiles.items():
            for key, filename in entries.items():
                if key in settings.get(tab, {}):
                    raise ApplyError(f"Duplicate setting: {tab}.{key}")
                secret_path = Path(filename)
                if not secret_path.is_absolute():
                    raise ApplyError(f"Secret path must be absolute: {tab}.{key}")
                contents = secret_path.read_text().rstrip("\n")
                field_schema = (
                    (schema or {})
                    .get("properties", {})
                    .get(tab, {})
                    .get("properties", {})
                    .get(key, {})
                )
                value: JsonValue
                if field_schema.get("type", "string") != "string":
                    value = TypeAdapter(JsonValue).validate_json(contents)
                else:
                    value = contents
                settings.setdefault(tab, {})[key] = value
        return settings
    except (OSError, ValueError, ValidationError) as exc:
        raise ApplyError("Cannot read configuration or secret files") from exc


def validate(settings: Settings, schema: dict[str, Any]) -> Settings:
    from .generated import Settings as GeneratedSettings

    try:
        jsonschema.validate(settings, schema)
        GeneratedSettings.model_validate(settings)
        return settings
    except (jsonschema.ValidationError, ValidationError) as exc:
        raise ApplyError("Invalid settings configuration") from exc


def write_atomic(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as output:
            output.write(contents)
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def plan_changes(
    live: Fields,
    desired: Settings,
    write_only: frozenset[tuple[str, str]],
    api_key: str,
    state: dict[str, str],
) -> tuple[Settings, bool, dict[str, str]]:
    changes: Settings = {}
    fingerprints: dict[str, str] = {}
    restart = False
    for tab, values in desired.items():
        for key, value in values.items():
            field = live.get(tab, {}).get(key)
            if field is None:
                raise ApplyError(f"Setting is unavailable: {tab}.{key}")
            if field.from_env:
                raise ApplyError(f"Setting is controlled by the environment: {tab}.{key}")
            if field.secret and not value:
                raise ApplyError(f"Shelfmark cannot clear a password field: {tab}.{key}")
            if (tab, key) in write_only:
                # The API masks these values, so only our last successful write is observable.
                name = f"{tab}.{key}"
                encoded = json.dumps(value, sort_keys=True).encode()
                fingerprint = hmac.new(api_key.encode(), encoded, hashlib.sha256).hexdigest()
                fingerprints[name] = fingerprint
                changed = state.get(name) != fingerprint
            else:
                changed = field.value != value
            if changed:
                changes.setdefault(tab, {})[key] = value
                restart = restart or field.requires_restart

    return changes, restart, fingerprints


def apply(
    api: Api,
    desired: Settings,
    marker: Path | None,
    dry_run: bool = False,
    *,
    write_only: frozenset[tuple[str, str]] = frozenset(),
    api_key: str = "",
) -> list[str]:
    live = api.get_settings()
    write_only = write_only.intersection(
        (tab, key) for tab, values in desired.items() for key in values
    )
    if write_only and not api_key:
        raise ApplyError("An API key is required for write-only settings")
    state_path = Path(f"{marker}.secrets") if marker and write_only else None
    try:
        state = (
            TypeAdapter(dict[str, str]).validate_json(state_path.read_text())
            if state_path and state_path.exists()
            else {}
        )
    except (OSError, ValidationError) as exc:
        raise ApplyError("Cannot read secret state") from exc
    changes, restart, fingerprints = plan_changes(live, desired, write_only, api_key, state)
    names = [f"{tab}.{key}" for tab, values in changes.items() for key in values]
    if dry_run or not changes:
        return names

    if restart and marker:
        write_atomic(marker, "restart required\n")
    for tab, values in changes.items():
        if not set(values).issubset(api.update(tab, values)):
            raise ApplyError(f"Update did not report all fields for tab {tab}")

    actual = api.get_settings()
    for tab, values in changes.items():
        for key, value in values.items():
            if (tab, key) in write_only:
                continue
            field = actual.get(tab, {}).get(key)
            if field is None or field.value != value:
                raise ApplyError(f"Setting did not take effect: {tab}.{key}")

    if state_path:
        write_atomic(state_path, json.dumps(fingerprints, sort_keys=True) + "\n")
    return names


def write_only_fields(schema: dict[str, Any]) -> frozenset[tuple[str, str]]:
    return frozenset(
        (tab, key)
        for tab, tab_schema in schema.get("properties", {}).items()
        for key, field_schema in tab_schema.get("properties", {}).items()
        if field_schema.get("writeOnly", False)
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply Shelfmark settings")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True, type=Path)
    parser.add_argument("--restart-marker", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        schema = json.loads(files("shelfmark_config").joinpath("schema.json").read_text())
        settings = read_config(args.config, schema)
        desired = validate(settings, schema)
        api_key = args.api_key_file.read_text().rstrip("\n")
        changed = apply(
            Client(args.url, api_key),
            desired,
            args.restart_marker,
            args.dry_run,
            write_only=write_only_fields(schema),
            api_key=api_key,
        )
        print(json.dumps(changed))
        return 0
    except (ApplyError, ApiError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
