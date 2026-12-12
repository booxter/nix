from typing import Protocol

import httpx
from config_reconcile import Object
from pydantic import JsonValue, TypeAdapter


class Api(Protocol):
    def get(self, path: str) -> JsonValue: ...

    def post(self, path: str, body: Object) -> JsonValue: ...


class Client:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def get(self, path: str) -> JsonValue:
        response = self.http.get(path).raise_for_status()
        return TypeAdapter(JsonValue).validate_json(response.content)

    def post(self, path: str, body: Object) -> JsonValue:
        response = self.http.post(path, json=body).raise_for_status()
        if not response.content:
            return None
        return TypeAdapter(JsonValue).validate_json(response.content)


def as_object(value: JsonValue) -> Object:
    if not isinstance(value, dict):
        raise ValueError("Expected a Jellyfin configuration object")
    return value
