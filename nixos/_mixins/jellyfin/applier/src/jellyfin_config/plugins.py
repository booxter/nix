from urllib.parse import quote
from uuid import UUID

import httpx
from config_reconcile import Object, overlay
from pydantic import BaseModel, Field, JsonValue, TypeAdapter

from .api import Api, as_object


class Plugin(BaseModel):
    id: UUID
    name: str
    configuration: Object = Field(default_factory=dict)


class Installed(BaseModel):
    id: UUID = Field(alias="Id")


def matches(current: JsonValue, desired: JsonValue) -> bool:
    # Plugin serializers add defaults even inside arrays such as Webhook targets.
    if isinstance(current, dict) and isinstance(desired, dict):
        return all(k in current and matches(current[k], v) for k, v in desired.items())
    if isinstance(current, list) and isinstance(desired, list):
        return len(current) == len(desired) and all(
            matches(a, b) for a, b in zip(current, desired, strict=True)
        )
    return current == desired


def reconcile_plugins(api: Api, plugins: list[Plugin], *, check: bool) -> list[str]:
    if not plugins:
        return []

    installed = TypeAdapter(list[Installed]).validate_python(api.get("/Plugins"))
    ids = {plugin.id for plugin in installed}
    pending = []
    for plugin in plugins:
        if plugin.id not in ids:
            pending.append(plugin.name)
            if not check:
                name = quote(plugin.name, safe="")
                api.post(f"/Packages/Installed/{name}?assemblyGuid={plugin.id}", {})
            continue

        if not plugin.configuration:
            continue
        path = f"/Plugins/{plugin.id}/Configuration"
        try:
            current = as_object(api.get(path))
        except httpx.HTTPStatusError as error:
            # Newly installed plugins expose configuration only after restart.
            if error.response.status_code != 404:
                raise
            pending.append(f"{plugin.name} (configuration unavailable)")
            continue

        if matches(current, plugin.configuration):
            continue
        pending.append(plugin.name)
        if not check:
            api.post(path, overlay(current, plugin.configuration))
            if not matches(api.get(path), plugin.configuration):
                raise ValueError(f"Read-back differs for {plugin.name}")
    return pending
