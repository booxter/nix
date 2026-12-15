from collections.abc import Iterator
from itertools import chain
from pathlib import Path
from typing import Protocol

import httpx
import ijson  # type: ignore[import-untyped]
from config_reconcile import Object
from config_reconcile.readiness import ready_get
from pydantic import BaseModel, JsonValue, StrictInt, TypeAdapter


class Movie(BaseModel):
    id: StrictInt
    path: Path
    qualityProfileId: StrictInt


class Api(Protocol):
    def get(self, route: str) -> JsonValue: ...

    def save(self, route: str, body: Object) -> int | None: ...


class MovieApi(Api, Protocol):
    def movies(self) -> Iterator[Movie]: ...


class Client:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http
        self.ready = False

    def get(self, route: str) -> JsonValue:
        if self.ready:
            response = self.http.get(route).raise_for_status()
        else:
            response = ready_get(self.http, route)
            self.ready = True
        return TypeAdapter(JsonValue).validate_json(response.content)

    def movies(self) -> Iterator[Movie]:
        with self.http.stream("GET", "movie") as response:
            response.raise_for_status()
            # The native item parser also accepts objects, which could silently
            # look like an empty library. Require an array before handing it off.
            chunks = response.iter_bytes(chunk_size=64 * 1024)
            first = next((chunk for chunk in chunks if chunk.strip()), b"")
            if not first.lstrip().startswith(b"["):
                raise ValueError("Expected a Radarr movie list")

            stream = ijson.from_iter(chain((first,), chunks))
            try:
                for item in ijson.items(stream, "item"):
                    yield Movie.model_validate(item)
            except ijson.JSONError:
                raise ValueError("Invalid Radarr movie list") from None

    def save(self, route: str, body: Object) -> int | None:
        if route == "movie/editor":
            self.http.put(route, json=body).raise_for_status()
        elif "id" in body:
            self.http.put(f"{route}/{body['id']}", json=body).raise_for_status()
        else:
            response = self.http.post(route, json=body).raise_for_status()
            if "implementation" in body:
                return identifier(
                    record(TypeAdapter(JsonValue).validate_json(response.content))["id"]
                )
        return None


def identifier(value: JsonValue) -> int:
    if type(value) is not int:
        raise ValueError("Expected a Servarr ID")
    return value


def record(value: JsonValue) -> Object:
    if not isinstance(value, dict):
        raise ValueError("Expected a Servarr object")
    return value


def rows(value: JsonValue) -> list[Object]:
    if not isinstance(value, list):
        raise ValueError("Expected a Servarr list")
    return [record(item) for item in value]


def indexed(value: JsonValue, key: str) -> dict[str, Object]:
    result = {}
    for row in rows(value):
        name = row.get(key)
        if not isinstance(name, str) or name in result:
            raise ValueError(f"Missing or ambiguous {key}")
        result[name] = row
    return result
