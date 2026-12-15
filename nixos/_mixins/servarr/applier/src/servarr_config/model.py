import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from config_reconcile import Object
from jsonschema import Draft7Validator
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


def credential(source: str) -> Path:
    if directory := os.getenv("CREDENTIALS_DIRECTORY"):
        return Path(directory) / hashlib.sha256(source.encode()).hexdigest()
    return Path(source)


class Definition(BaseModel):
    model_config = ConfigDict(extra="allow")

    properties: dict[str, Object] = Field(default_factory=dict)


class Schema(BaseModel):
    prefix: str
    resources: dict[str, str]
    definitions: dict[str, Definition]

    def properties(self, route: str) -> dict[str, Object]:
        if route not in self.resources:
            raise ValueError(f"Unsupported resource: {route}")
        properties = self.definitions[self.resources[route]].properties.copy()
        if "qualityProfileId" in properties:
            properties["qualityProfile"] = {"type": "string", "minLength": 1}
        if "tags" in properties:
            properties["tagNames"] = {"type": "array", "items": {"type": "string", "minLength": 1}}
        return properties

    def collection(self, route: str, source: str) -> dict[str, Object]:
        properties = self.properties(route).copy()
        if "implementation" in properties:
            properties["secretValues"] = {
                "type": "object",
                "additionalProperties": {"type": "string", "minLength": 1},
            }
        validator = Draft7Validator(
            {
                "definitions": self.model_dump()["definitions"],
                "type": "object",
                "properties": properties,
                "additionalProperties": False,
            }
        )
        entries = TypeAdapter(dict[str, Object]).validate_json(credential(source).read_bytes())
        if not all(name and validator.is_valid(entry) for name, entry in entries.items()):
            raise ValueError(f"Invalid private collection: {route}")
        return entries


class MovieProfiles(BaseModel):
    root: Path
    variants: dict[str, str]


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Object] = Field(default_factory=dict)
    resources: dict[str, dict[str, Object]] = Field(default_factory=dict)
    resourceFiles: dict[str, str] = Field(default_factory=dict)
    movieProfiles: MovieProfiles | None = None

    def load_collections(self, schema: Schema) -> None:
        for route, source in self.resourceFiles.items():
            if route.startswith("config/") or route in self.resources:
                raise ValueError(f"Invalid or duplicate collection: {route}")
            self.resources[route] = schema.collection(route, source)


@dataclass(frozen=True)
class Target:
    route: str
    name: str | None
    desired: Object
    private: bool = False

    @property
    def label(self) -> str:
        if self.name is None or self.private:
            return self.route
        return f"{self.route}/{self.name}"


def identity(route: str) -> str:
    return {"tag": "label", "rootfolder": "path", "qualitydefinition": "title"}.get(route, "name")
