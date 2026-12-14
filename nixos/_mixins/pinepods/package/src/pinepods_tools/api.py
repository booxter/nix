from __future__ import annotations

import httpx
from argon2 import PasswordHasher
from config_reconcile.readiness import probe_get

from .models import (
    CreateAdminRequest,
    CreateAdminResponse,
    SelfServiceStatus,
)


class PinepodsApiError(RuntimeError):
    pass


class PinepodsApi:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def self_service_status(self, timeout: float) -> SelfServiceStatus:
        try:
            response = probe_get(self.client, "/api/data/self_service_status", timeout)
            return SelfServiceStatus.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PinepodsApiError("PinePods setup request failed") from error
        except ValueError as error:
            raise PinepodsApiError("PinePods returned invalid self-service status") from error

    def create_admin(self, request: CreateAdminRequest) -> CreateAdminResponse:
        # Unlike login, the first-admin endpoint expects a client-generated hash.
        payload = request.model_copy(update={"password": PasswordHasher().hash(request.password)})
        try:
            response = self.client.post("/api/data/create_first", json=payload.model_dump())
            response.raise_for_status()
            return CreateAdminResponse.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PinepodsApiError("PinePods administrator creation failed") from error
        except ValueError as error:
            raise PinepodsApiError(
                "PinePods did not return the created administrator ID"
            ) from error
