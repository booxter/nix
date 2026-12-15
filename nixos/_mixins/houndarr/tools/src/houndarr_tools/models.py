from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from config_reconcile import Object
from jsonschema import Draft7Validator
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from .schema import settings_schema

Interface = Literal["lidarr", "radarr", "readarr", "sonarr", "whisparr-v2", "whisparr-v3"]
SETTINGS = settings_schema()
_validator = Draft7Validator(SETTINGS)


class ActiveError(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    timestamp: str | None
    message: str | None
    reason: str | None
    failures_count: int


class InstanceStatus(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    enabled: StrictBool | None = False
    active_error: ActiveError | None = None


class StatusResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    instances: tuple[InstanceStatus, ...]


@dataclass(frozen=True)
class StatusSnapshot:
    timestamp: float
    ok: bool
    enabled_instances: int
    active_error_instances: int


class ApiKeyCredential(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)


class DesiredInstance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(min_length=1)
    display_name: str = Field(alias="displayName", min_length=1)
    interface: Interface
    url: str = Field(min_length=1)
    enabled: bool
    credential: ApiKeyCredential
    settings: dict[str, str | StrictInt | StrictBool | list[str]]

    @model_validator(mode="after")
    def validate_settings(self) -> DesiredInstance:
        if error := next(_validator.iter_errors(self.settings), None):
            raise ValueError(f"Invalid Houndarr setting at {error.json_path}: {error.message}")
        interface = self.interface.replace("-", "_")
        for name in self.settings:
            if (
                name.endswith("_search_mode")
                and name.removeprefix("upgrade_") != f"{interface}_search_mode"
            ):
                raise ValueError(f"{name} does not apply to {self.interface}")
        return self


class ReconcileConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instances: tuple[DesiredInstance, ...]


@dataclass(frozen=True)
class CurrentInstance:
    id: int
    name: str
    interface: Interface
    url: str
    api_key: str
    enabled: bool
    values: Object
