"""Export Shelfmark's registered settings without loading an installation's state."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class Schema(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    kind: Literal["object", "array", "string", "number", "boolean"] = Field(alias="type")
    title: str | None = None
    description: str | None = None
    properties: dict[str, Schema] | None = None
    additional_properties: bool | None = Field(default=None, alias="additionalProperties")
    items: Schema | None = None
    required: list[str] | None = None
    choices: list[JsonValue] | None = Field(default=None, alias="enum")
    minimum: float | None = None
    maximum: float | None = None
    max_length: int | None = Field(default=None, alias="maxLength")
    secret: bool | None = Field(default=None, alias="x-shelfmark-secret")
    restart: bool | None = Field(default=None, alias="x-shelfmark-requires-restart")
    env_var: str | None = Field(default=None, alias="x-shelfmark-env-var")
    version: str | None = Field(default=None, alias="x-shelfmark-version")
    write_only: bool | None = Field(default=None, alias="writeOnly")


class Choice(BaseModel):
    value: str


class Column(BaseModel):
    key: str
    label: str = ""
    type: str
    options: list[Choice] | None = None


class RegistryField(Protocol):
    key: str
    label: str
    description: str
    env_supported: bool
    requires_restart: bool

    def get_env_var_name(self) -> str: ...


class Tab(Protocol):
    name: str
    display_name: str


class Registry(Protocol):
    def get_all_settings_tabs(self) -> list[Tab]: ...

    def iter_value_fields(self, tab: Tab) -> Iterator[RegistryField]: ...

    def PasswordField(self, *, key: str, label: str, env_var: str) -> RegistryField: ...

    def serialize_field(
        self, field: RegistryField, tab_name: str, *, include_value: bool
    ) -> object: ...


class ProbeResponse(BaseModel):
    value: str


def choice_values(choices: Sequence[Choice]) -> list[JsonValue]:
    return list(dict.fromkeys(choice.value for choice in choices))


def static_choices(value: object) -> list[JsonValue] | None:
    # Callable choices can query clients, indexers or libraries. They belong to
    # the running installation and must never become build-time enums.
    if callable(value) or value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("Expected a list of settings choices")
    return choice_values([Choice.model_validate(choice) for choice in value])


def object_schema(properties: dict[str, Schema]) -> Schema:
    return Schema(kind="object", properties=properties, additional_properties=False)


def column_schema(column: Column) -> Schema:
    if column.type in {"text", "path", "select", "password"}:
        return Schema(
            kind="string",
            description=column.label,
            choices=choice_values(column.options) if column.options else None,
            secret=column.type == "password" or None,
        )
    if column.type == "multiselect":
        return Schema(
            kind="array",
            items=Schema(
                kind="string",
                choices=choice_values(column.options) if column.options else None,
            ),
        )
    raise ValueError(f"Unsupported table column type: {column.type}")


def table_schema(field: RegistryField) -> Schema:
    columns: object = getattr(field, "columns", None)
    if callable(columns):
        # This callback only derives columns from registered release sources.
        # Fail closed when upstream introduces a different dynamic table.
        if (
            getattr(columns, "__module__", "") != "shelfmark.config.users_settings"
            or getattr(columns, "__name__", "") != "_get_request_policy_rule_columns"
        ):
            raise ValueError(f"Unsupported dynamic table: {field.key}")
        columns = columns()
    if not isinstance(columns, list):
        raise ValueError(f"Missing columns for {field.key}")
    parsed = [Column.model_validate(column) for column in columns]
    result = Schema(
        kind="array",
        items=object_schema({column.key: column_schema(column) for column in parsed}),
    )
    result.secret = any(column.type == "password" for column in parsed) or None
    return result


def field_schema(field: RegistryField, *, passwords_readable: bool = True) -> Schema:
    kind = type(field).__name__
    if kind in {"TextField", "PasswordField", "SelectField"}:
        result = Schema(kind="string")
        if kind == "SelectField":
            result.choices = static_choices(getattr(field, "options", None))
        if kind == "TextField":
            result.max_length = getattr(field, "max_length", None)
        if kind == "PasswordField":
            result.secret = True
            result.write_only = None if passwords_readable else True
    elif kind == "CheckboxField":
        result = Schema(kind="boolean")
    elif kind == "NumberField":
        result = Schema(
            kind="number",
            minimum=getattr(field, "min_value", None),
            maximum=getattr(field, "max_value", None),
        )
    elif kind in {"MultiSelectField", "TagListField"}:
        result = Schema(
            kind="array",
            items=Schema(
                kind="string",
                choices=static_choices(getattr(field, "options", None)),
            ),
        )
    elif kind == "OrderableListField":
        row = object_schema({"id": Schema(kind="string"), "enabled": Schema(kind="boolean")})
        row.required = ["id", "enabled"]
        result = Schema(kind="array", items=row)
    elif kind == "TableField":
        result = table_schema(field)
    else:
        raise ValueError(f"Unsupported settings field: {field.key} ({kind})")

    result.description = field.description or field.label
    result.restart = field.requires_restart or None
    result.env_var = field.get_env_var_name() if field.env_supported else None
    return result


def export_schema(registry: Registry, version: str, *, passwords_readable: bool = True) -> Schema:
    tabs = {}
    for tab in sorted(registry.get_all_settings_tabs(), key=lambda tab: tab.name):
        fields = {
            field.key: field_schema(field, passwords_readable=passwords_readable)
            for field in registry.iter_value_fields(tab)
        }
        if fields:
            tabs[tab.name] = object_schema(dict(sorted(fields.items())))

    result = object_schema(tabs)
    result.title = "Settings"
    result.version = version
    return result


def can_read_passwords(registry: Registry) -> bool:
    # Probe the packaged serializer with an invented environment value. This
    # records the API contract without reading any installation's credentials.
    name = "SHELFMARK_SCHEMA_PASSWORD_PROBE"
    value = "schema-probe-value"
    field = registry.PasswordField(key=name, label=name, env_var=name)
    os.environ[name] = value
    try:
        response = ProbeResponse.model_validate(
            registry.serialize_field(field, "security", include_value=True)
        )
    finally:
        del os.environ[name]
    if response.value not in {"", value}:
        raise ValueError("Unrecognized password serialization contract")
    return response.value == value


def load_registry(source: Path) -> Registry:
    sys.path.insert(0, str(source))
    for module in (
        "shelfmark.config.settings",
        "shelfmark.config.security",
        "shelfmark.config.users_settings",
        "shelfmark.config.notifications_settings",
        "shelfmark.metadata_providers",
        "shelfmark.release_sources",
    ):
        importlib.import_module(module)
    return cast("Registry", importlib.import_module("shelfmark.core.settings_registry"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="shelfmark-schema-") as temporary:
        # Only a clean environment gives reproducible registry defaults and
        # keeps imports from reading or modifying a real Shelfmark installation.
        os.environ.clear()
        os.environ.update(
            CONFIG_DIR=temporary, LOG_ROOT=temporary, TMP_DIR=temporary, ENABLE_LOGGING="false"
        )
        registry = load_registry(args.source.resolve())
        schema = export_schema(
            registry, args.version, passwords_readable=can_read_passwords(registry)
        )

    args.output.write_text(
        json.dumps(
            schema.model_dump(by_alias=True, exclude_none=True),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
