import json
from importlib.resources import files
from typing import Protocol

import jsonschema
from config_reconcile import Object, difference, overlay
from pydantic import BaseModel, ConfigDict


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    settings: Object
    downloadFolderPath: str
    libraryRoots: list[str]
    lidarrUrl: str
    lidarr: Object
    enabled: bool
    priority: int

    def validate_settings(self) -> None:
        schema = json.loads(files("aurral_config").joinpath("schema.json").read_text())
        jsonschema.validate({"settings": self.settings, "lidarr": self.lidarr}, schema)


class Api(Protocol):
    def get(self, path: str) -> Object: ...
    def write(self, method: str, path: str, payload: Object) -> None: ...


class ConfigError(Exception):
    pass


class Folder(BaseModel):
    path: str
    readable: bool


class Library(BaseModel):
    folders: list[Folder]


class Capability(BaseModel):
    key: str
    enabled: bool


class Plugin(BaseModel):
    id: str
    settings: Object
    enabled: bool
    priority: int
    capabilities: list[Capability]


class Plugins(BaseModel):
    safeMode: bool
    plugins: list[Plugin]


FOLDERS = "/library/files/read-only-folders"


def read_folders(api: Api) -> dict[str, bool]:
    library = Library.model_validate(api.get(FOLDERS))
    return {folder.path: folder.readable for folder in library.folders}


def reconcile_folders(api: Api, roots: list[str]) -> None:
    # Removing a folder also changes the index. Leave undeclared folders alone.
    folders = read_folders(api)
    missing = set(roots).difference(folders)
    for path in sorted(missing):
        api.write("POST", FOLDERS, {"path": path})
    if missing:
        folders = read_folders(api)
    if not all(folders.get(path) for path in roots):
        raise ConfigError("Aurral cannot read a declared library folder")


def read_lidarr(api: Api) -> Object:
    plugins = Plugins.model_validate(api.get("/plugins"))
    if plugins.safeMode:
        raise ConfigError("Aurral plugins are in safe mode")
    for plugin in plugins.plugins:
        if plugin.id == "lidarr":
            return {
                "enabled": plugin.enabled,
                "priority": plugin.priority,
                "settings": plugin.settings,
                "capabilities": {cap.key: cap.enabled for cap in plugin.capabilities},
            }
    raise ConfigError("Aurral Lidarr plugin is missing")


def reconcile(api: Api, config: Config, ticketmaster_key: str, lidarr_key: str) -> None:
    config.validate_settings()
    bootstrap = api.get("/health/bootstrap")
    if bootstrap.get("proxyAuthEnabled") is not True:
        raise ConfigError("Aurral proxy authentication is disabled")
    if bootstrap.get("onboardingRequired") is True:
        api.write(
            "POST",
            "/onboarding/complete",
            {
                "security": {"localNetworkBypass": {"enabled": False}},
                "downloadFolderPath": config.downloadFolderPath,
            },
        )
        bootstrap = api.get("/health/bootstrap")
    if bootstrap.get("onboardingRequired") is not False:
        raise ConfigError("Aurral onboarding is incomplete")

    settings = overlay(
        config.settings,
        {
            "downloadFolderPath": config.downloadFolderPath,
            "integrations": {"ticketmaster": {"apiKey": ticketmaster_key}},
        },
    )
    patch = difference(api.get("/settings"), settings)
    if patch:
        api.write("POST", "/settings", patch)
        if difference(api.get("/settings"), settings):
            raise ConfigError("Aurral did not apply server settings")

    reconcile_folders(api, config.libraryRoots)
    desired: Object = {
        "enabled": config.enabled,
        "priority": config.priority,
        "settings": {**config.lidarr, "url": config.lidarrUrl, "apiKey": lidarr_key},
        "capabilities": {"downloadSource": True},
    }
    patch = difference(read_lidarr(api), desired)
    if patch:
        api.write("PUT", "/plugins/lidarr", patch)
        if difference(read_lidarr(api), desired):
            raise ConfigError("Aurral did not apply Lidarr settings")
