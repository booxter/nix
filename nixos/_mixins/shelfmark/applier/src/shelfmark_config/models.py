from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, JsonValue

Settings = dict[str, dict[str, JsonValue]]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    settings: Settings = {}
    secretFiles: dict[str, dict[str, str]] = {}


class LiveField(BaseModel):
    key: str | None = None
    type: str = ""
    value: JsonValue = None
    fromEnv: bool = False
    requiresRestart: bool = False
    boundFields: list["LiveField"] = []


class Tab(BaseModel):
    name: str
    fields: list[LiveField]


class SettingsResponse(BaseModel):
    tabs: list[Tab]


class UpdateResponse(BaseModel):
    success: bool
    updated: list[str]


@dataclass(frozen=True)
class Field:
    value: JsonValue
    from_env: bool
    requires_restart: bool
    secret: bool


Fields = dict[str, dict[str, Field]]
