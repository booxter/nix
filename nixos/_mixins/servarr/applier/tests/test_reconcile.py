import json
from copy import deepcopy
from pathlib import Path

import pytest
from config_reconcile import Object
from pydantic import JsonValue
from servarr_config.export import export_config
from servarr_config.model import Definition, Manifest, Schema
from servarr_config.reconcile import Plan, reconcile


class Server:
    def __init__(self) -> None:
        self.routes: Object = {
            "config/mediamanagement": {"id": 4, "copyUsingHardlinks": True, "future": 42},
            "applications": [
                {
                    "id": 2,
                    "name": "Sonarr",
                    "implementation": "Sonarr",
                    "syncLevel": "fullSync",
                    "fields": [
                        {"name": "apiKey", "privacy": "apiKey", "value": "sensitive"},
                        {"name": "baseUrl", "privacy": "normal", "value": "private-url"},
                        {"name": "useSsl", "privacy": "normal", "type": "checkbox", "value": False},
                    ],
                }
            ],
            "tag": [],
            "qualityprofile": [
                {
                    "name": "HD",
                    "id": 7,
                    "formatItems": [
                        {"name": "English", "format": 42, "score": 3},
                        {"name": "Other", "format": 5, "score": 7},
                    ],
                }
            ],
            "customformat": [
                {
                    "name": "English",
                    "id": 42,
                    "specifications": [
                        {"name": "Language", "fields": [{"name": "value", "value": 1}]}
                    ],
                }
            ],
        }
        resources = {
            "config/mediamanagement": ["copyUsingHardlinks"],
            "applications": ["implementation", "syncLevel", "fields"],
            "tag": [],
            "qualityprofile": ["scores"],
            "customformat": ["specifications"],
        }
        self.schema = Schema(
            prefix="/api/v1/",
            resources={k: k for k in resources},
            definitions={
                k: Definition(properties={p: {} for p in props}) for k, props in resources.items()
            },
        )
        self.writes = 0

    def get(self, route: str) -> JsonValue:
        return deepcopy(self.routes[route])

    def save(self, route: str, body: Object) -> int | None:
        self.writes += 1
        if isinstance(self.routes[route], list):
            self.routes[route] = [{"id": 1, **body}]
            if "id" not in body and "implementation" in body:
                return 1
        else:
            self.routes[route] = body
        return None

    def run(
        self, config: Manifest, *, check: bool = False, previous: dict[str, str] | None = None
    ) -> Plan:
        return reconcile(
            self, self.schema, config, check=check, previous=previous or {}, key=b"test"
        )


def test_reconcile() -> None:
    api = Server()
    config = Manifest(
        settings={"mediamanagement": {"copyUsingHardlinks": False}},
        resources={
            "tag": {"music": {}},
            "qualityprofile": {"HD": {"scores": {"English": 50}}},
            "customformat": {"English": {"specifications": {"Language": {"fields": {"value": 2}}}}},
        },
    )
    assert len(api.run(config, check=True).writes) == 4
    assert not api.writes
    api.run(config)
    assert api.routes["config/mediamanagement"] == {
        "copyUsingHardlinks": False,
        "future": 42,
        "id": 4,
    }
    assert api.routes["qualityprofile"] == [
        {
            "name": "HD",
            "id": 7,
            "formatItems": [
                {"name": "English", "format": 42, "score": 50},
                {"name": "Other", "format": 5, "score": 7},
            ],
        }
    ]
    assert api.run(config).writes == []
    assert api.writes == 4


def test_create_profile_by_name() -> None:
    api = Server()
    api.schema.definitions["qualityprofile"].properties.update(items={}, language={}, cutoff={})
    api.routes["qualityprofile"] = []
    api.routes["qualityprofile/schema"] = {
        "items": [
            {"id": 22, "name": "WEB", "items": [{"quality": {"id": 5}}]},
            {"quality": {"id": 7, "name": "Bluray"}, "items": []},
        ],
    }
    api.routes["customformat/schema"] = [
        {
            "implementation": "LanguageSpecification",
            "fields": [{"name": "value", "selectOptions": [{"name": "Original", "value": -2}]}],
        }
    ]
    profile: Object = {
        "language": "Original",
        "items": [{"name": "Bluray", "allowed": False}, {"name": "WEB", "allowed": True}],
        "cutoff": "WEB",
    }
    config = Manifest(resources={"qualityprofile": {"Movies": profile}})
    api.run(config)
    assert api.routes["qualityprofile"] == [
        {
            "name": "Movies",
            "id": 1,
            "language": {"name": "Original", "id": -2},
            "cutoff": 22,
            "items": [
                {"quality": {"id": 7, "name": "Bluray"}, "items": [], "allowed": False},
                {
                    "id": 22,
                    "name": "WEB",
                    "allowed": True,
                    "items": [{"quality": {"id": 5}, "allowed": True}],
                },
            ],
        }
    ]
    assert not api.run(config).writes
    config.resources["qualityprofile"]["Movies"]["cutoff"] = "Unknown"
    with pytest.raises(ValueError, match="cutoff"):
        api.run(config)


def test_secrets_and_export(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    api = Server()
    exported = export_config(api, api.schema)
    assert "sensitive" not in exported.model_dump_json()
    assert "private-url" not in exported.model_dump_json()
    assert "apiKey" in capsys.readouterr().err
    assert not api.run(exported).writes
    secret = tmp_path / "password"
    secret.write_text("first")
    provider = exported.resources["applications"]["Sonarr"]
    provider["fields"] = {"useSsl": True}
    provider["secretFiles"] = {"apiKey": str(secret)}
    first = api.run(exported)
    assert api.writes == 1
    assert not api.run(exported, previous=first.fingerprints).writes
    secret.write_text("changed")
    assert api.run(exported, previous=first.fingerprints).writes


def test_import_list_resolves_profile_and_creates_tag() -> None:
    api = Server()
    api.schema.resources["importlist"] = "list"
    api.schema.definitions["list"] = Definition(properties={"qualityProfileId": {}, "tags": {}})
    api.routes["importlist"] = [{"name": "Shorts", "id": 10}]
    config = Manifest(
        resources={"importlist": {"Shorts": {"qualityProfile": "Missing", "tagNames": ["shorts"]}}}
    )
    with pytest.raises(ValueError, match="Unknown quality profile"):
        api.run(config)
    assert not api.writes
    config.resources["importlist"]["Shorts"]["qualityProfile"] = "HD"
    api.run(config)
    assert api.routes["importlist"] == [
        {"id": 10, "name": "Shorts", "qualityProfileId": 7, "tags": [1]}
    ]
    assert not api.run(config).writes


def test_create_private_provider(tmp_path: Path) -> None:
    api = Server()
    api.routes["applications"] = []
    api.routes["applications/schema"] = [
        {
            "implementation": "Cardigann",
            "fields": [
                {"name": "definitionFile", "value": definition, "privacy": "normal"},
                {"name": "password", "privacy": "password"},
            ],
            "configContract": definition,
        }
        for definition in ["other", "correct"]
    ]
    source = tmp_path / "providers"
    provider = {
        "implementation": "Cardigann",
        "fields": {"definitionFile": "correct"},
        "secretValues": {"password": "test-password"},
    }
    source.write_text(json.dumps({"Tracker": provider}))
    config = Manifest(resourceFiles={"applications": str(source)})
    config.load_collections(api.schema)
    assert api.run(config, check=True).writes
    assert not api.routes["applications"]
    plan = api.run(config)
    assert "correct" in json.dumps(api.routes["applications"])
    assert "other" not in json.dumps(api.routes["applications"])
    assert "test-password" not in json.dumps(plan.fingerprints)
    assert not api.run(config, previous=plan.fingerprints).writes


def test_private_provider_rotation(tmp_path: Path) -> None:
    api = Server()
    source = tmp_path / "providers"
    previous: dict[str, str] = {}
    for token in ("initial-key", "rotated-key"):
        provider = {"implementation": "Sonarr", "secretValues": {"apiKey": token}}
        source.write_text(json.dumps({"Sonarr": provider}))
        config = Manifest(resourceFiles={"applications": str(source)})
        config.load_collections(api.schema)
        plan = api.run(config, previous=previous)
        assert len(plan.writes) == 1
        assert token in json.dumps(api.routes["applications"])
        assert token not in json.dumps(plan.fingerprints)
        previous = plan.fingerprints
        assert not api.run(config, previous=previous).writes


@pytest.mark.parametrize(
    "invalid",
    [
        {"unknown": True},
        {"fields": ["wrong type"]},
        {"secretFiles": {"apiKey": "/etc/passwd"}},
        {"secretValues": {"apiKey": ""}},
    ],
)
def test_invalid_private_collection(tmp_path: Path, invalid: Object) -> None:
    api = Server()
    api.schema.definitions["applications"].properties["fields"] = {"type": "object"}
    source = tmp_path / "private"
    source.write_text(json.dumps({"Hidden": invalid}))
    config = Manifest(resourceFiles={"applications": str(source)})
    with pytest.raises(ValueError, match="Invalid private collection") as error:
        config.load_collections(api.schema)
    assert "Hidden" not in str(error.value)


@pytest.mark.parametrize(
    "declaration",
    [
        {"applications": {"Sonarr": {"implementation": "Lidarr"}}},
        {"applications": {"Sonarr": {"implementation": "Sonarr", "fields": {"apiKey": "bad"}}}},
        {"applications": {"Sonarr": {"implementation": "Sonarr", "fields": {"invalid": True}}}},
        {"applications": {"Sonarr": {"implementation": "Sonarr", "fields": {"useSsl": 1}}}},
        {"qualityprofile": {"HD": {"scores": {"Unknown": 1}}}},
        {"qualityprofile": {"Missing": {}}},
        {"customformat": {"English": {"specifications": {"Missing": {}}}}},
        {"unknown": {"Missing": {}}},
    ],
)
def test_preflight(declaration: dict[str, dict[str, Object]]) -> None:
    api = Server()
    config = Manifest(
        settings={"mediamanagement": {"copyUsingHardlinks": False}}, resources=declaration
    )
    with pytest.raises(ValueError):
        api.run(config)
    assert not api.writes
