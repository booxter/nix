from dataclasses import dataclass

from config_reconcile import Object
from pydantic import BaseModel, ConfigDict, Field


class Definition(BaseModel):
    properties: dict[str, Object] = Field(default_factory=dict)


class Schema(BaseModel):
    prefix: str
    resources: dict[str, str]
    definitions: dict[str, Definition]

    def properties(self, route: str) -> dict[str, Object]:
        if route not in self.resources:
            raise ValueError(f"Unsupported resource: {route}")
        return self.definitions[self.resources[route]].properties


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Object] = Field(default_factory=dict)
    resources: dict[str, dict[str, Object]] = Field(default_factory=dict)


@dataclass(frozen=True)
class Target:
    route: str
    name: str | None
    desired: Object

    @property
    def label(self) -> str:
        if self.name is None:
            return self.route
        return f"{self.route}/{self.name}"


def identity(route: str) -> str:
    return {"tag": "label", "rootfolder": "path", "qualitydefinition": "title"}.get(route, "name")
