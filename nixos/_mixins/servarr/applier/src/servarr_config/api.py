from typing import Protocol

import httpx
from config_reconcile import Object
from config_reconcile.readiness import ready_get
from pydantic import JsonValue, TypeAdapter


class Api(Protocol):
    def get(self, route: str) -> JsonValue: ...

    def save(self, route: str, body: Object) -> int | None: ...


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
