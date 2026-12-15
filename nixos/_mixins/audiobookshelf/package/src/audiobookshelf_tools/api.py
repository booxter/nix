from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

import httpx
from config_reconcile.readiness import probe_get, wait_for

from .models import CurrentLibraries, CurrentSettings, Users


class AudiobookshelfError(RuntimeError):
    pass


class AuthenticationRejected(AudiobookshelfError):
    pass


class ReadinessTimeout(AudiobookshelfError):
    pass


class ApiNotReady(AudiobookshelfError):
    def __init__(self, status_code: int | None) -> None:
        self.status_code = status_code
        status = str(status_code) if status_code is not None else "unreachable"
        super().__init__(f"Audiobookshelf API is not ready: {status}")


class InvalidResponse(AudiobookshelfError):
    pass


class UpdateFailed(AudiobookshelfError):
    def __init__(self, setting: str, status_code: int | None) -> None:
        self.status_code = status_code
        status = str(status_code) if status_code is not None else "unreachable"
        super().__init__(f"failed to update Audiobookshelf {setting}; HTTP status: {status}")


class AudiobookshelfApi(Protocol):
    def users(self) -> Users: ...

    def email_settings(self) -> CurrentSettings: ...

    def update_email_settings(self, settings: Mapping[str, object]) -> None: ...

    def auth_settings(self) -> CurrentSettings: ...

    def settings(self) -> CurrentSettings: ...

    def libraries(self) -> CurrentLibraries: ...

    def update_auth_settings(self, settings: Mapping[str, object]) -> None: ...

    def update_settings(self, settings: Mapping[str, object]) -> None: ...

    def create_library(self, settings: Mapping[str, object]) -> None: ...

    def update_library(self, library_id: str, settings: Mapping[str, object]) -> None: ...


class HttpAudiobookshelfApi:
    def __init__(
        self,
        client: httpx.Client,
        *,
        timeout: float,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self.client = client
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep

    def _request_json(self, method: str, path: str, setting: str) -> object:
        try:
            response = self.client.request(method, path)
        except httpx.RequestError as error:
            raise ApiNotReady(None) from error
        if response.status_code in (401, 403):
            raise AuthenticationRejected("Audiobookshelf API token was rejected")
        if response.status_code != 200:
            raise ApiNotReady(response.status_code)
        try:
            return response.json()
        except ValueError as error:
            raise InvalidResponse(f"Audiobookshelf returned invalid {setting}") from error

    def auth_settings(self) -> CurrentSettings:
        try:
            response = wait_for(
                lambda budget: probe_get(self.client, "/api/auth-settings", budget),
                timeout=self.timeout,
                clock=self.clock,
                sleep=self.sleep,
            )
            return CurrentSettings.model_validate_json(response.content)
        except TimeoutError as error:
            raise ReadinessTimeout(f"Audiobookshelf {error}") from error
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (401, 403):
                raise AuthenticationRejected("Audiobookshelf API token was rejected") from error
            raise ApiNotReady(error.response.status_code) from error
        except ValueError as error:
            raise InvalidResponse("Audiobookshelf returned invalid auth settings") from error

    def users(self) -> Users:
        try:
            return Users.model_validate(self._request_json("GET", "/api/users", "users"))
        except ValueError:
            raise InvalidResponse("Audiobookshelf returned invalid users") from None

    def email_settings(self) -> CurrentSettings:
        response = self._request_json("GET", "/api/emails/settings", "email settings")
        try:
            if not isinstance(response, dict):
                raise ValueError
            return CurrentSettings.model_validate(response["settings"])
        except (ValueError, KeyError):
            raise InvalidResponse("Audiobookshelf returned invalid email settings") from None

    def update_email_settings(self, settings: Mapping[str, object]) -> None:
        self._write("PATCH", "/api/emails/settings", "email settings", settings)

    def settings(self) -> CurrentSettings:
        try:
            response = self._request_json("POST", "/api/authorize", "settings")
            if not isinstance(response, dict):
                raise ValueError
            return CurrentSettings.model_validate(response["serverSettings"])
        except (KeyError, ValueError) as error:
            raise InvalidResponse("Audiobookshelf returned invalid settings") from error

    def libraries(self) -> CurrentLibraries:
        try:
            return CurrentLibraries.model_validate(
                self._request_json("GET", "/api/libraries", "libraries")
            )
        except ValueError as error:
            raise InvalidResponse("Audiobookshelf returned invalid libraries") from error

    def _write(self, method: str, path: str, setting: str, settings: Mapping[str, object]) -> None:
        try:
            response = self.client.request(method, path, json=settings)
        except httpx.RequestError as error:
            raise UpdateFailed(setting, None) from error
        if not response.is_success:
            raise UpdateFailed(setting, response.status_code)

    def update_auth_settings(self, settings: Mapping[str, object]) -> None:
        self._write("PATCH", "/api/auth-settings", "OIDC settings", settings)

    def update_settings(self, settings: Mapping[str, object]) -> None:
        self._write("PATCH", "/api/settings", "server settings", settings)

    def create_library(self, settings: Mapping[str, object]) -> None:
        self._write("POST", "/api/libraries", "library", settings)

    def update_library(self, library_id: str, settings: Mapping[str, object]) -> None:
        self._write("PATCH", f"/api/libraries/{library_id}", "library", settings)
