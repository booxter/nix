from __future__ import annotations

from collections.abc import Mapping

import httpx
from argon2 import PasswordHasher
from config_reconcile.readiness import probe_get
from pydantic import BaseModel, StrictBool, TypeAdapter

from .generated import (
    CreateFirstAdminRequest,
    CreateFirstAdminResponse,
    SelfServiceStatusResponse,
)


class PinepodsApiError(RuntimeError):
    pass


class PinepodsApi:
    def __init__(self, client: httpx.Client, api_key: str | None = None) -> None:
        self.client = client
        self.headers = {"Api-Key": api_key} if api_key else {}

    def request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, int] | None = None,
        json: Mapping[str, object] | None = None,
    ) -> object:
        try:
            response = self.client.request(
                method, f"/api/data/{endpoint}", headers=self.headers, params=params, json=json
            )
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise PinepodsApiError(f"PinePods API request failed: {endpoint}") from None

    @staticmethod
    def parse[T: BaseModel](model: type[T], value: object, endpoint: str) -> T:
        try:
            return model.model_validate(value)
        except ValueError:
            raise PinepodsApiError(f"Invalid PinePods response: {endpoint}") from None

    def downloads_enabled(self) -> bool:
        result = self.request("GET", "download_status")
        try:
            return TypeAdapter(StrictBool).validate_python(result)
        except ValueError:
            raise PinepodsApiError("Invalid PinePods download status") from None

    def self_service_status(self, timeout: float) -> SelfServiceStatusResponse:
        try:
            response = probe_get(self.client, "/api/data/self_service_status", timeout)
            return SelfServiceStatusResponse.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PinepodsApiError("PinePods setup request failed") from error
        except ValueError as error:
            raise PinepodsApiError("PinePods returned invalid self-service status") from error

    def create_admin(self, request: CreateFirstAdminRequest) -> CreateFirstAdminResponse:
        if not all(request.model_dump().values()):
            raise PinepodsApiError("PinePods administrator details must not be empty")
        # Unlike login, the first-admin endpoint expects a client-generated hash.
        payload = request.model_copy(update={"password": PasswordHasher().hash(request.password)})
        try:
            response = self.client.post("/api/data/create_first", json=payload.model_dump())
            response.raise_for_status()
            return CreateFirstAdminResponse.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PinepodsApiError("PinePods administrator creation failed") from error
        except ValueError as error:
            raise PinepodsApiError(
                "PinePods did not return the created administrator ID"
            ) from error
