from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import jsonschema
import pytest
from shelfmark_config.schema import RegistryField, Schema, Tab, export_schema, field_schema


@dataclass
class FakeField:
    key: str = "VALUE"
    label: str = "Value"
    description: str = ""
    env_supported: bool = True
    requires_restart: bool = False

    def get_env_var_name(self) -> str:
        return f"ENV_{self.key}"


@dataclass
class TextField(FakeField):
    max_length: int | None = None


class PasswordField(FakeField):
    pass


class CheckboxField(FakeField):
    pass


@dataclass
class NumberField(FakeField):
    min_value: float | None = None
    max_value: float | None = None


@dataclass
class SelectField(FakeField):
    options: object = field(default_factory=list)


class MultiSelectField(SelectField):
    pass


class TagListField(FakeField):
    pass


class OrderableListField(FakeField):
    pass


@dataclass
class TableField(FakeField):
    columns: object = field(default_factory=list)


@dataclass
class FakeTab:
    name: str = "general"
    display_name: str = "General"


class FakeRegistry:
    def __init__(self, fields: list[RegistryField]) -> None:
        self.fields = fields

    def get_all_settings_tabs(self) -> list[Tab]:
        return [FakeTab()]

    def iter_value_fields(self, tab: Tab) -> Iterator[RegistryField]:
        return iter(self.fields)


def document(schema: Schema) -> dict[str, Any]:
    return schema.model_dump(by_alias=True, exclude_none=True)


def validate(value: object, schema: Schema) -> None:
    jsonschema.validate(value, document(schema))


def test_sparse_settings_preserve_explicit_empty_values() -> None:
    schema = export_schema(
        FakeRegistry([CheckboxField("FLAG"), NumberField("COUNT"), TextField("TEXT")]),
        "1.7.0",
    )
    for desired in ({}, {"general": {}}, {"general": {"FLAG": False, "COUNT": 0, "TEXT": ""}}):
        validate(desired, schema)

    assert schema.version == "1.7.0"
    with pytest.raises(jsonschema.ValidationError):
        validate({"general": {"UNKNOWN": "value"}}, schema)
    with pytest.raises(jsonschema.ValidationError):
        validate({"unknown": {}}, schema)


@pytest.mark.parametrize(
    ("setting", "valid", "invalid"),
    [
        (CheckboxField(), False, 0),
        (NumberField(min_value=0, max_value=2), 0.5, 3),
        (TextField(max_length=3), "abc", "abcd"),
        (PasswordField(), "private", None),
        (SelectField(options=[{"value": "chosen"}]), "chosen", "other"),
        (MultiSelectField(options=[{"value": "chosen"}]), ["chosen"], ["other"]),
        (TagListField(), ["one", "two"], [1]),
        (OrderableListField(), [{"id": "source", "enabled": False}], [{"id": "source"}]),
    ],
)
def test_field_constraints(setting: RegistryField, valid: object, invalid: object) -> None:
    schema = field_schema(setting)
    validate(valid, schema)
    with pytest.raises(jsonschema.ValidationError):
        validate(invalid, schema)


def test_tables_keep_nested_secrets_and_row_constraints() -> None:
    schema = field_schema(
        TableField(
            columns=[
                {"key": "name", "type": "text"},
                {"key": "path", "type": "path"},
                {"key": "api_key", "type": "password"},
                {"key": "mode", "type": "select", "options": [{"value": "enabled"}]},
                {"key": "events", "type": "multiselect", "options": [{"value": "all"}]},
            ]
        )
    )
    validate(
        [{"name": "indexer", "api_key": "private", "mode": "enabled", "events": ["all"]}], schema
    )
    assert schema.secret
    assert schema.items is not None
    assert schema.items.properties is not None
    assert schema.items.properties["api_key"].secret
    with pytest.raises(jsonschema.ValidationError):
        validate([{"unknown": "value"}], schema)
    with pytest.raises(jsonschema.ValidationError):
        validate([{"events": ["other"]}], schema)


def test_dynamic_choices_are_never_called() -> None:
    def unavailable_choices() -> list[dict[str, str]]:
        pytest.fail("Choices require a running installation")

    for setting_type in (SelectField, MultiSelectField):
        schema = field_schema(setting_type(options=unavailable_choices))
        value: object = "configured-later" if setting_type is SelectField else ["configured-later"]
        validate(value, schema)


def test_metadata_describes_environment_and_restart_behavior() -> None:
    schema = field_schema(TextField(label="Fallback", requires_restart=True))
    assert schema.description == "Fallback"
    assert schema.env_var == "ENV_VALUE"
    assert schema.restart
    local = field_schema(TextField(description="Help", env_supported=False))
    assert local.description == "Help"
    assert local.env_var is None


@pytest.mark.parametrize(
    "setting",
    [
        FakeField(),
        SelectField(options="invalid"),
        TableField(columns=None),
        TableField(columns=[{"key": "unsupported", "type": "unknown"}]),
    ],
)
def test_unsupported_registry_data_fails_closed(setting: RegistryField) -> None:
    with pytest.raises(ValueError):
        field_schema(setting)


def test_unknown_dynamic_tables_are_rejected_without_execution() -> None:
    def unavailable_columns() -> list[dict[str, str]]:
        pytest.fail("Unknown table callbacks must not execute")

    with pytest.raises(ValueError, match="Unsupported dynamic table"):
        field_schema(TableField(columns=unavailable_columns))


def test_registry_derived_policy_columns_are_supported() -> None:
    def columns() -> list[dict[str, str]]:
        return [{"key": "source", "type": "select"}]

    policy_columns: Callable[[], list[dict[str, str]]] = columns
    policy_columns.__module__ = "shelfmark.config.users_settings"
    policy_columns.__name__ = "_get_request_policy_rule_columns"
    schema = field_schema(TableField(columns=policy_columns))
    validate([{"source": "configured-later"}], schema)
