from pathlib import Path

import pytest
from pydantic import JsonValue
from seerr_config.model import ApplyError, Configuration, Object, Resource, Target
from seerr_config.reconcile import reconcile


class SettingsApi:
    def __init__(self, live: JsonValue) -> None:
        self.live = live
        self.writes: list[Object] = []

    def get(self, path: str) -> JsonValue:
        return self.live

    def write(self, method: str, path: str, body: Object) -> None:
        self.writes.append(body)
        if isinstance(self.live, list):
            self.live = [{**body, "id": int(path.rsplit("/", 1)[1])}]
        else:
            self.live = body


def test_replace_preserves_unknown_fields_and_explicit_empty_array() -> None:
    resource = Resource(
        model="SonarrSettings",
        read="/sonarr",
        write="/sonarr/{id}",
        key="id",
        method="PUT",
        body="overlayOnCurrent",
    )
    config = Configuration(settings={"sonarr": {"3": {"tags": [], "options": {"enabled": False}}}})
    targets = list(config.targets({"sonarr": resource}))
    api = SettingsApi([{"id": 3, "tags": [1], "options": {"enabled": True, "future": "keep"}}])
    assert reconcile(api, targets, check=True, mark_restart=lambda: None) == ["sonarr.3"]
    assert api.writes == []
    reconcile(api, targets, check=False, mark_restart=lambda: None)
    assert api.writes == [{"tags": [], "options": {"enabled": False, "future": "keep"}}]
    assert reconcile(api, targets, check=False, mark_restart=lambda: None) == []
    assert len(api.writes) == 1


def test_named_integration_adopts_existing_library() -> None:
    resource = Resource(
        model="RadarrSettings",
        read="/radarr",
        write="/radarr/{id}",
        key="name",
        method="PUT",
        body="overlayOnCurrent",
    )
    endpoint: Object = {
        "hostname": "localhost",
        "port": 7878,
        "is4k": False,
        "activeDirectory": "/movies",
    }
    config = Configuration(settings={"radarr": {"Movies": endpoint}})
    targets = list(config.targets({"radarr": resource}))
    existing: Object = {**endpoint, "id": 42, "name": "localhost"}
    api = SettingsApi([existing, existing])
    with pytest.raises(ApplyError, match="Ambiguous"):
        reconcile(api, targets, check=False, mark_restart=lambda: None)
    assert not api.writes
    api.live = [existing]
    reconcile(api, targets, check=False, mark_restart=lambda: None)
    assert api.live == [{**endpoint, "id": 42, "name": "Movies"}]


def test_missing_id_prevents_partial_adoption() -> None:
    resource = Resource(model="Rows", read="/rows", write="/rows/{id}", key="id", method="PUT")
    config = Configuration(settings={"rows": {"0": {"x": 2}, "9": {"x": 3}}})
    api = SettingsApi([{"id": 0, "x": 1}])
    with pytest.raises(ApplyError, match=r"missing rows\.9"):
        reconcile(
            api, list(config.targets({"rows": resource})), check=False, mark_restart=lambda: None
        )
    assert api.writes == []


def test_partial_write_and_readback_failure(tmp_path: Path) -> None:
    resource = Resource(
        model="Settings", read="/settings", write="/settings", method="POST", restart=True
    )
    target = Target("settings", resource, None, {"enabled": False, "value": 2})
    api = SettingsApi({"enabled": True, "value": 2})
    marker = tmp_path / "restart"
    # This server drops an unmanaged-in-the-write but declared field.
    with pytest.raises(ApplyError, match="Read-back differs"):
        reconcile(api, [target], check=False, mark_restart=marker.touch)
    assert api.writes == [{"enabled": False}]
    assert marker.exists()


def test_credentials_loaded_at_runtime(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.write_text('{"settings":{},"secretFiles":{"chat.options.token":"/run/secrets/bot"}}')
    resource = Resource(
        model="Chat", read="/chat", write="/chat", method="POST", secrets=["options.token"]
    )
    credential = tmp_path / "chat.options.token"
    credential.write_text("first\n")
    for expected in ("first", "rotated"):
        cfg = Configuration.load(config, {"chat": resource}, tmp_path)
        assert cfg.settings == {"chat": {"options": {"token": expected}}}
        credential.write_text("rotated")
