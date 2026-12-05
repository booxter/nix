import json
from importlib.resources import files
from pathlib import Path

import pytest
from conftest import ServerState
from shelfmark_config.app import main, validate


def test_dry_run_validates_and_reports_only_names(
    server: ServerState, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server.response = {
        "tabs": [{"name": "advanced", "fields": [{"key": "COVERS_CACHE_ENABLED", "value": True}]}]
    }
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"settings": {"advanced": {"COVERS_CACHE_ENABLED": False}}}))
    api_key = tmp_path / "api-key"
    api_key.write_text("secret-api-key\n")
    assert (
        main(
            [
                "--config",
                str(config),
                "--url",
                server.url,
                "--api-key-file",
                str(api_key),
                "--dry-run",
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert json.loads(output.out) == ["advanced.COVERS_CACHE_ENABLED"]
    assert "secret-api-key" not in output.out + output.err
    assert [request[0] for request in server.requests] == ["GET"]


def test_invalid_settings_fail_before_http(
    server: ServerState, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"settings": {"advanced": {"COVERS_CACHE_ENABLED": "private"}}}))
    api_key = tmp_path / "api-key"
    api_key.write_text("secret-api-key")
    assert (
        main(
            [
                "--config",
                str(config),
                "--url",
                server.url,
                "--api-key-file",
                str(api_key),
                "--dry-run",
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert "Invalid settings configuration" in output.err
    assert "private" not in output.out + output.err
    assert "secret-api-key" not in output.out + output.err
    assert not server.requests


def test_integer_setting_remains_integer_after_validation() -> None:
    schema = json.loads(files("shelfmark_config").joinpath("schema.json").read_text())
    result = validate({"advanced": {"COVERS_CACHE_TTL": 42}}, schema)
    assert type(result["advanced"]["COVERS_CACHE_TTL"]) is int
