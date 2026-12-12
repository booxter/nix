from typing import Protocol

import httpx
from config_reconcile import Object
from pydantic import JsonValue, TypeAdapter


class Api(Protocol):
    def get(self, route: str) -> JsonValue: ...

    def save(self, route: str, body: Object) -> None: ...


class Client:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def get(self, route: str) -> JsonValue:
        response = self.http.get(route).raise_for_status()
        return TypeAdapter(JsonValue).validate_json(response.content)

    def save(self, route: str, body: Object) -> None:
        if "id" in body:
            self.http.put(f"{route}/{body['id']}", json=body).raise_for_status()
        else:
            self.http.post(route, json=body).raise_for_status()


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
