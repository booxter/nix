from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter

type Object = dict[str, JsonValue]


class ApplyError(Exception):
    pass


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    read: str
    write: str
    method: Literal["PUT", "POST"]
    body: Literal["changedFields", "overlayOnCurrent"] = "changedFields"
    key: str | None = None
    fields: list[str] | None = None
    exclude: list[str] = Field(default_factory=list)
    secrets: list[str] = Field(default_factory=list)
    readFields: dict[str, str] = Field(default_factory=dict)
    restart: bool = False


def as_object(value: JsonValue, context: str) -> Object:
    if not isinstance(value, dict):
        raise ApplyError(f"Expected an object for {context}")
    return value


@dataclass(frozen=True)
class Target:
    name: str
    resource: Resource
    identity: str | None
    desired: Object

    @property
    def label(self) -> str:
        return self.name if self.identity is None else f"{self.name}.{self.identity}"

    def path(self, current: Object) -> str:
        if self.identity is None:
            return self.resource.write
        prefix, _, template = self.resource.write.partition("{")
        _, _, suffix = template.partition("}")
        identity = str(current["id"]) if self.resource.key == "name" else self.identity
        return prefix + quote(identity, safe="") + suffix

    def current(self, data: JsonValue) -> Object:
        if self.resource.key is None:
            return as_object(data, self.label)
        if not isinstance(data, list):
            raise ApplyError(f"Expected a list for {self.name}")
        records = [as_object(item, self.name) for item in data]
        matches = [row for row in records if str(row[self.resource.key]) == self.identity]
        if self.resource.key == "name" and not matches:
            # Adopt a renamed integration only when its server and library agree.
            keys = ("hostname", "port", "is4k", "activeDirectory")
            matches = [row for row in records if all(row.get(k) == self.desired[k] for k in keys)]
            if not matches:
                return {}
        if len(matches) > 1:
            raise ApplyError(f"Ambiguous integration {self.label}")
        if matches:
            return matches[0]
        raise ApplyError(f"Cannot adopt missing {self.label}")


class Configuration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Object]
    secretFiles: dict[str, Path] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, resources: dict[str, Resource], credentials: Path | None) -> Self:
        config = cls.model_validate_json(path.read_bytes())
        for field, source in config.secretFiles.items():
            name, *parts = field.split(".")
            resource = resources[name]
            nested = parts[1:] if resource.key is not None else parts
            if ".".join(nested) not in resource.secrets:
                raise ApplyError(f"Unknown secret field {field}")
            obj = config.settings.setdefault(name, {})
            for part in parts[:-1]:
                obj = as_object(obj.setdefault(part, {}), field)
            if parts[-1] in obj:
                raise ApplyError(f"Conflicting declarations for {field}")
            secret = source if credentials is None else credentials / field
            obj[parts[-1]] = secret.read_text().rstrip("\n")
        return config

    def targets(self, resources: dict[str, Resource]) -> Iterator[Target]:
        for name, desired in self.settings.items():
            resource = resources[name]
            if resource.key is None:
                if desired:
                    yield Target(name, resource, None, desired)
                continue
            for identity, values in desired.items():
                fields = as_object(values, name)
                if resource.key == "name":
                    fields["name"] = identity
                if fields:
                    yield Target(name, resource, identity, fields)


def load_resources(path: Path) -> dict[str, Resource]:
    return TypeAdapter(dict[str, Resource]).validate_json(path.read_bytes())
