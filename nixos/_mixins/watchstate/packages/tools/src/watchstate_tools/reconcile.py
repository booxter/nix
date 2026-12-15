"""Manage WatchState's Jellyfin backends without resetting their sync state."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import httpx
from config_reconcile import Object, difference
from config_reconcile.readiness import ready_get
from pydantic import BaseModel, Field, JsonValue, TypeAdapter

from .auth import read_secret

type BackendName = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
type Accounts = Annotated[dict[BackendName, str], Field(min_length=1)]


class ReconciliationError(ValueError):
    """Only include diagnostics safe for the journal."""


class Config(BaseModel):
    watchstate: str
    jellyfin: str
    backendUrl: str
    settings: Object


class Column(BaseModel):
    key: str
    type: str


class Backend(BaseModel):
    name: str


class Server(BaseModel):
    Id: str = Field(min_length=1)


class User(Server):
    Name: str


def fields(data: Object, prefix: str = "") -> Iterator[tuple[str, JsonValue]]:
    for key, value in data.items():
        if "." in key:
            raise ReconciliationError("expected nested settings")
        path = prefix + key
        if isinstance(value, dict):
            yield from fields(value, path + ".")
        else:
            yield path, value


def validate_settings(settings: Object, columns: list[Column]) -> None:
    # Use the running image's schema. PATCH silently casts incorrectly typed values.
    types = {column.key: column.type for column in columns}
    expected = {"bool": bool, "int": int, "float": float, "string": str, "array": list}
    for key, value in fields(settings):
        if key not in {"import.enabled", "export.enabled"} and not key.startswith("options."):
            raise ReconciliationError("unexpected backend setting")
        if type(value) is not expected.get(types.get(key, "")):
            raise ReconciliationError("unknown or mistyped backend setting")


def read_backend(client: httpx.Client, name: str) -> Object:
    response = client.get(f"backend/{name}").raise_for_status()
    return TypeAdapter(Object).validate_json(response.content)


def reconcile(
    client: httpx.Client, jellyfin: httpx.Client, config: Config, accounts: Accounts, token: str
) -> int:
    spec = ready_get(client, "backends/spec", timeout=120)
    validate_settings(config.settings, TypeAdapter(list[Column]).validate_json(spec.content))
    server = Server.model_validate_json(ready_get(jellyfin, "System/Info").content)
    users = TypeAdapter(list[User]).validate_json(jellyfin.get("Users").raise_for_status().content)
    existing = client.get("backends").raise_for_status()
    names = {item.name for item in TypeAdapter(list[Backend]).validate_json(existing.content)}

    # Resolve and check every identity before writing anything. Reassigning a
    # backend can merge unrelated watch histories on the next scheduled sync.
    changes: dict[str, Object] = {}
    desired: dict[str, Object] = {}
    for name, username in accounts.items():
        matches = [user.Id for user in users if user.Name == username]
        if len(matches) != 1:
            raise ReconciliationError("missing or ambiguous Jellyfin account")
        identity: Object = {"type": "jellyfin", "user": matches[0], "uuid": server.Id}
        desired[name] = {**config.settings, **identity, "url": config.backendUrl, "token": token}
        if name in names:
            current = read_backend(client, name)
            if difference(current, identity):
                raise ReconciliationError("backend identity mismatch")
            changed = difference(current, desired[name])
            if changed:
                changes[name] = changed
        else:
            changes[name] = desired[name]

    for name, changed in changes.items():
        if name in names:
            updates = [{"key": key, "value": value} for key, value in fields(changed)]
            client.patch(f"backend/{name}", json=updates).raise_for_status()
        else:
            client.post("backends", json={"name": name, **changed}).raise_for_status()
        if difference(read_backend(client, name), desired[name]):
            raise ReconciliationError("backend did not converge")
    return len(changes)


def run(config: Config, credentials: Path) -> int:
    accounts: Accounts = TypeAdapter(Accounts).validate_json(
        (credentials / "backends").read_bytes()
    )
    token = read_secret(credentials / "jellyfinApiKey")
    key = read_secret(credentials / "apiKey")
    with (
        httpx.Client(
            base_url=config.watchstate, headers={"Authorization": f"Bearer {key}"}, timeout=30
        ) as client,
        httpx.Client(
            base_url=config.jellyfin, headers={"Authorization": f'MediaBrowser Token="{token}"'}
        ) as jellyfin,
    ):
        return reconcile(client, jellyfin, config, accounts, token)


def main() -> None:
    try:
        config = Config.model_validate_json(Path(sys.argv[1]).read_bytes())
        count = run(config, Path(os.environ["CREDENTIALS_DIRECTORY"]))
    except (ReconciliationError, TimeoutError) as error:
        raise SystemExit(f"WatchState reconciliation failed: {error}") from None
    except httpx.HTTPStatusError as error:
        raise SystemExit(
            f"WatchState reconciliation failed (HTTP {error.response.status_code})"
        ) from None
    except (ValueError, KeyError, TypeError, OSError, httpx.HTTPError) as error:
        raise SystemExit(f"WatchState reconciliation failed ({type(error).__name__})") from None
    print(f"WatchState backends changed: {count}")
