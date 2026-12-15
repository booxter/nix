"""Build a partial settings schema from Houndarr's writable instance fields."""

import json
from dataclasses import fields

from houndarr import __version__  # type: ignore[import-untyped]
from houndarr.repositories.instances import (  # type: ignore[import-untyped]
    InstanceInsert,
    InstanceUpdate,
)
from pydantic import TypeAdapter
from pydantic.json_schema import JsonSchemaValue

# The web API registry, systemd credentials and instance declaration own these.
IDENTITY = {"name", "type", "url", "api_key", "enabled"}


def settings_schema() -> JsonSchemaValue:
    # Updates also contain scheduler cursors and runtime counters. Only expose
    # fields that can be supplied on creation and changed afterwards.
    schema = TypeAdapter(InstanceInsert).json_schema()
    writable = {field.name for field in fields(InstanceUpdate)}
    properties: dict[str, JsonSchemaValue] = {}
    for name, field_schema in schema["properties"].items():
        if name in IDENTITY or name not in writable:
            continue
        if name.startswith("tag_filter_"):
            properties[name] = {"type": "array", "items": {"type": "string", "minLength": 1}}
            continue
        node = field_schema
        if "$ref" in node:
            node = schema["$defs"][node["$ref"].removeprefix("#/$defs/")]
        setting = {key: value for key, value in node.items() if key not in {"title", "default"}}
        if setting["type"] == "integer":
            setting["minimum"] = minimum(name)
        properties[name] = setting

    return {
        "version": __version__,
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
    }


def minimum(name: str) -> int:
    # Dataclasses lack bounds. Keep the Nix lower bounds and run Houndarr's
    # complete validators on the effective settings at reconciliation time.
    if name == "upgrade_cooldown_days":
        return 7
    if name.endswith("batch_size") or name in {"sleep_interval_mins", "upgrade_series_window_size"}:
        return 1
    return 0


def main() -> None:
    print(json.dumps(settings_schema(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
