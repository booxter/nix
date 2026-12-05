import time

import httpx
from pydantic import JsonValue, ValidationError

from .models import Field, Fields, LiveField, SettingsResponse, UpdateResponse


class ApiError(Exception):
    pass


def add_fields(items: list[LiveField], fields: dict[str, Field]) -> None:
    for item in items:
        if item.key is not None:
            fields[item.key] = Field(
                item.value, item.fromEnv, item.requiresRestart, item.type == "PasswordField"
            )
        add_fields(item.boundFields, fields)


def parse_fields(data: object) -> Fields:
    try:
        response = SettingsResponse.model_validate(data)
    except ValidationError as exc:
        raise ApiError("Invalid settings response") from exc
    result: Fields = {}
    for tab in response.tabs:
        fields: dict[str, Field] = {}
        add_fields(tab.fields, fields)
        result[tab.name] = fields
    return result


class Client:
    def __init__(self, url: str, api_key: str, *, attempts: int = 30, interval: float = 1) -> None:
        self.attempts = attempts
        self.interval = interval
        self.client = httpx.Client(
            base_url=url.rstrip("/"), headers={"X-Api-Key": api_key}, timeout=10.0
        )

    def get_settings(self) -> Fields:
        for attempt in range(self.attempts):
            try:
                response = self.client.get("/api/settings")
                if response.status_code < 500:
                    response.raise_for_status()
                    return parse_fields(response.json())
            except httpx.HTTPStatusError as exc:
                raise ApiError(
                    f"Settings request failed (HTTP {exc.response.status_code})"
                ) from exc
            except (httpx.TransportError, ValueError):
                pass
            if attempt < self.attempts - 1:
                time.sleep(self.interval)
        raise ApiError("Shelfmark did not become ready")

    def update(self, tab: str, values: dict[str, JsonValue]) -> set[str]:
        try:
            response = self.client.put(f"/api/settings/{tab}", json=values)
            response.raise_for_status()
            result = UpdateResponse.model_validate(response.json())
            if not result.success:
                raise ApiError(f"Update failed for tab {tab}")
            return set(result.updated)
        except httpx.HTTPStatusError as exc:
            raise ApiError(
                f"Update failed for tab {tab} (HTTP {exc.response.status_code})"
            ) from exc
        except (httpx.TransportError, ValueError, ValidationError) as exc:
            raise ApiError(f"Update failed for tab {tab}") from exc
