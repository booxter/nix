import json
from pathlib import Path
from typing import Any

import pytest
from shelfmark_config.api import parse_fields
from shelfmark_config.app import ApplyError, apply, read_config, write_only_fields
from shelfmark_config.models import Field, Fields


class FakeApi:
    def __init__(self, fields: Fields) -> None:
        self.fields = fields
        self.updates: list[tuple[str, dict[str, Any]]] = []
        self.omit_update = False
        self.ignore_update = False
        self.mask_secrets = False

    def get_settings(self) -> Fields:
        if self.mask_secrets:
            return {
                tab: {
                    key: Field(
                        "" if value.secret else value.value,
                        value.from_env,
                        value.requires_restart,
                        value.secret,
                    )
                    for key, value in fields.items()
                }
                for tab, fields in self.fields.items()
            }
        return self.fields

    def update(self, tab: str, values: dict[str, Any]) -> set[str]:
        self.updates.append((tab, values))
        if not self.ignore_update:
            for key, value in values.items():
                old = self.fields[tab][key]
                self.fields[tab][key] = Field(value, old.from_env, old.requires_restart, old.secret)
        return set() if self.omit_update else set(values)


def field(value: Any, *, env: bool = False, restart: bool = False, secret: bool = False) -> Field:
    return Field(value, env, restart, secret)


def test_nested_fields_and_passwords() -> None:
    fields = parse_fields(
        {
            "tabs": [
                {
                    "name": "general",
                    "fields": [
                        {
                            "key": "component",
                            "type": "CustomComponentField",
                            "boundFields": [
                                {
                                    "key": "PASSWORD",
                                    "type": "PasswordField",
                                    "value": None,
                                    "requiresRestart": True,
                                },
                            ],
                        },
                    ],
                }
            ]
        }
    )
    assert fields["general"]["PASSWORD"] == field(None, restart=True, secret=True)


def test_apply_only_changes_and_is_idempotent(tmp_path: Path) -> None:
    api = FakeApi(
        {
            "general": {
                "ENABLED": field(True),
                "COUNT": field(5),
                "PASSWORD": field(None, restart=True, secret=True),
            }
        }
    )
    desired = {"general": {"ENABLED": False, "COUNT": 0, "PASSWORD": "secret"}}
    marker = tmp_path / "restart"
    assert apply(api, desired, marker) == [
        "general.ENABLED",
        "general.COUNT",
        "general.PASSWORD",
    ]
    assert marker.exists()
    marker.unlink()
    assert apply(api, desired, marker) == []
    assert not marker.exists()
    assert len(api.updates) == 1


@pytest.mark.parametrize("bad_field", [None, field("value", env=True)])
def test_all_fields_checked_before_writes(tmp_path: Path, bad_field: Field | None) -> None:
    fields = {"GOOD": field(1)}
    if bad_field is not None:
        fields["BAD"] = bad_field
    api = FakeApi({"general": fields})
    with pytest.raises(ApplyError):
        apply(api, {"general": {"GOOD": 2, "BAD": "new"}}, tmp_path / "marker")
    assert not api.updates


def test_dry_run_does_not_write(tmp_path: Path) -> None:
    api = FakeApi({"tab": {"SECRET": field(None, restart=True, secret=True)}})
    marker = tmp_path / "marker"
    assert apply(api, {"tab": {"SECRET": "secret"}}, marker, True) == ["tab.SECRET"]
    assert not api.updates
    assert not list(tmp_path.iterdir())


def test_secret_drift_is_corrected_and_unchanged_secrets_are_not_written(tmp_path: Path) -> None:
    api = FakeApi(
        {
            "tab": {
                "PASSWORD": field("outdated", secret=True),
                "INDEXERS": field([{"api_key": "old"}]),
            }
        }
    )
    desired = {"tab": {"PASSWORD": "private", "INDEXERS": [{"api_key": "new"}]}}
    assert apply(api, desired, tmp_path / "marker") == ["tab.PASSWORD", "tab.INDEXERS"]
    assert apply(api, desired, tmp_path / "marker") == []
    assert len(api.updates) == 1
    api.fields["tab"]["PASSWORD"] = field("changed externally", secret=True)
    assert apply(api, desired, tmp_path / "marker") == ["tab.PASSWORD"]


def test_secret_update_must_take_effect_without_exposing_value(tmp_path: Path) -> None:
    api = FakeApi({"tab": {"PASSWORD": field("old", secret=True)}})
    api.ignore_update = True
    with pytest.raises(ApplyError) as error:
        apply(api, {"tab": {"PASSWORD": "private"}}, tmp_path / "marker")
    assert "did not take effect" in str(error.value)
    assert "private" not in str(error.value)


def test_structured_secret_update_must_take_effect(tmp_path: Path) -> None:
    api = FakeApi({"tab": {"INDEXERS": field([{"api_key": "old"}])}})
    api.ignore_update = True
    with pytest.raises(ApplyError) as error:
        apply(api, {"tab": {"INDEXERS": [{"api_key": "private"}]}}, tmp_path / "marker")
    assert "did not take effect" in str(error.value)
    assert "private" not in str(error.value)


def test_write_only_password_converges_and_rotation_is_applied(tmp_path: Path) -> None:
    api = FakeApi({"tab": {"PASSWORD": field("old", restart=True, secret=True)}})
    api.mask_secrets = True
    marker = tmp_path / "marker"
    write_only = frozenset({("tab", "PASSWORD")})
    desired = {"tab": {"PASSWORD": "private"}}
    assert apply(api, desired, marker, write_only=write_only, api_key="key") == ["tab.PASSWORD"]
    assert marker.exists()
    assert "private" not in marker.with_name("marker.secrets").read_text()
    marker.unlink()
    assert apply(api, desired, marker, write_only=write_only, api_key="key") == []
    assert not marker.exists()
    assert apply(
        api, {"tab": {"PASSWORD": "rotated"}}, marker, write_only=write_only, api_key="key"
    ) == ["tab.PASSWORD"]
    assert marker.exists()
    assert len(api.updates) == 2


def test_write_only_failure_does_not_record_success(tmp_path: Path) -> None:
    api = FakeApi({"tab": {"PASSWORD": field("old", restart=True, secret=True)}})
    api.mask_secrets = True
    api.omit_update = True
    marker = tmp_path / "marker"
    with pytest.raises(ApplyError):
        apply(
            api,
            {"tab": {"PASSWORD": "private"}},
            marker,
            write_only=frozenset({("tab", "PASSWORD")}),
            api_key="key",
        )
    assert marker.exists()
    assert not marker.with_name("marker.secrets").exists()


def test_write_only_comes_from_schema() -> None:
    schema = {
        "properties": {
            "tab": {
                "properties": {
                    "MASKED": {"writeOnly": True},
                    "READABLE_SECRET": {"x-shelfmark-secret": True},
                }
            }
        }
    }
    assert write_only_fields(schema) == frozenset({("tab", "MASKED")})


@pytest.mark.parametrize("failure", ["missing", "ineffective"])
def test_failed_update_keeps_restart_marker(tmp_path: Path, failure: str) -> None:
    api = FakeApi({"tab": {"SECRET": field(None, restart=True, secret=True), "VALUE": field(0)}})
    api.omit_update = failure == "missing"
    api.ignore_update = failure == "ineffective"
    marker = tmp_path / "marker"
    with pytest.raises(ApplyError):
        apply(api, {"tab": {"SECRET": "secret", "VALUE": 1}}, marker)
    assert marker.exists()


def test_secret_files_overlay_and_duplicate_rejected(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("password\n")
    config = tmp_path / "config"
    config.write_text(
        json.dumps(
            {
                "settings": {"tab": {"FLAG": False}},
                "secretFiles": {"tab": {"PASSWORD": str(secret)}},
            }
        )
    )
    settings = read_config(config)
    assert settings == {"tab": {"FLAG": False, "PASSWORD": "password"}}
    config.write_text(
        json.dumps(
            {
                "settings": {"tab": {"PASSWORD": "other"}},
                "secretFiles": {"tab": {"PASSWORD": str(secret)}},
            }
        )
    )
    with pytest.raises(ApplyError, match="Duplicate"):
        read_config(config)


def test_structured_secret_file_is_decoded(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text('[{"api_key": "private"}]')
    config = tmp_path / "config"
    config.write_text(json.dumps({"secretFiles": {"tab": {"INDEXERS": str(secret)}}}))
    schema = {"properties": {"tab": {"properties": {"INDEXERS": {"type": "array"}}}}}
    settings = read_config(config, schema)
    assert settings == {"tab": {"INDEXERS": [{"api_key": "private"}]}}


@pytest.mark.parametrize("content", ["[]", "null", '{"settings": []}', '{"other": 1}'])
def test_invalid_config_fails_without_exposing_input(tmp_path: Path, content: str) -> None:
    config = tmp_path / "config"
    config.write_text(content)
    with pytest.raises(ApplyError, match="Cannot read configuration"):
        read_config(config)


def test_inline_secret_rejected(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.write_text(json.dumps({"settings": {"tab": {"PASSWORD": "private"}}}))
    schema = {"properties": {"tab": {"properties": {"PASSWORD": {"x-shelfmark-secret": True}}}}}
    with pytest.raises(ApplyError, match="Secret must use a runtime file") as error:
        read_config(config, schema)
    assert "private" not in str(error.value)
