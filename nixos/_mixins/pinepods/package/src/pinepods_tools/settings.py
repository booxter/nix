from collections.abc import Callable
from typing import Protocol

from config_reconcile import Object, difference, overlay
from pydantic import BaseModel, ConfigDict, StrictBool

from .api import PinepodsApi, PinepodsApiError
from .generated import (
    AiSettingsUpdate,
    DownloadMetadataSettings,
    SelfServiceStatusResponse,
    SetPodping,
    YtDlpSettingsUpdate,
)


class ServerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    downloadsEnabled: StrictBool
    selfServiceEnabled: StrictBool
    podping: SetPodping
    ytDlp: YtDlpSettingsUpdate
    downloadMetadata: DownloadMetadataSettings
    ai: Object


class CurrentAI(BaseModel):
    # The GET response has no OpenAPI schema. Require all fields that the
    # server would reset if we omitted them on POST.
    transcription_model: str
    whisper_device: str
    whisper_compute_type: str
    llm_backend: str
    llm_model: str | None
    llm_url: str | None
    has_api_key: StrictBool


class AIResponse(BaseModel):
    settings: CurrentAI


class UpdateServices(BaseModel):
    podping: SetPodping


class YtDlpResponse(BaseModel):
    settings: YtDlpSettingsUpdate


class SettingsApi(Protocol):
    def downloads_enabled(self) -> bool: ...
    def toggle_downloads(self) -> None: ...
    def self_service_enabled(self) -> bool: ...
    def toggle_self_service(self) -> None: ...
    def podping(self) -> SetPodping: ...
    def update_podping(self, request: SetPodping) -> None: ...
    def ytdlp(self) -> YtDlpSettingsUpdate: ...
    def update_ytdlp(self, request: YtDlpSettingsUpdate) -> None: ...
    def download_metadata(self) -> DownloadMetadataSettings: ...
    def update_download_metadata(self, request: DownloadMetadataSettings) -> None: ...
    def ai_settings(self) -> CurrentAI: ...
    def update_ai(self, request: AiSettingsUpdate) -> None: ...


class HttpSettingsApi(PinepodsApi):
    def self_service_enabled(self) -> bool:
        endpoint = "admin_self_service_status"
        return self.parse(SelfServiceStatusResponse, self.request("GET", endpoint), endpoint).status

    def toggle_self_service(self) -> None:
        self.request("POST", "enable_disable_self_service")

    def podping(self) -> SetPodping:
        endpoint = "update_services"
        return self.parse(UpdateServices, self.request("GET", endpoint), endpoint).podping

    def update_podping(self, request: SetPodping) -> None:
        self.request("PUT", "update_services/podping", json=request.model_dump())

    def ytdlp(self) -> YtDlpSettingsUpdate:
        endpoint = "ytdlp_settings"
        return self.parse(YtDlpResponse, self.request("GET", endpoint), endpoint).settings

    def update_ytdlp(self, request: YtDlpSettingsUpdate) -> None:
        self.request("POST", "ytdlp_settings", json=request.model_dump())

    def download_metadata(self) -> DownloadMetadataSettings:
        endpoint = "download_metadata_settings"
        return self.parse(DownloadMetadataSettings, self.request("GET", endpoint), endpoint)

    def update_download_metadata(self, request: DownloadMetadataSettings) -> None:
        self.request("POST", "download_metadata_settings", json=request.model_dump())

    def toggle_downloads(self) -> None:
        self.request("POST", "enable_disable_downloads")

    def ai_settings(self) -> CurrentAI:
        return self.parse(AIResponse, self.request("GET", "ai_settings"), "ai_settings").settings

    def update_ai(self, request: AiSettingsUpdate) -> None:
        self.request("POST", "ai_settings", json=request.model_dump(exclude_unset=True))


def ensure[T](name: str, read: Callable[[], T], expected: T, write: Callable[[], None]) -> bool:
    if read() == expected:
        return False
    # Some endpoints toggle a boolean. Never retry a write without a fresh read.
    write()
    if read() != expected:
        raise PinepodsApiError(f"PinePods did not apply {name} settings")
    return True


def reconcile(api: SettingsApi, settings: ServerSettings) -> bool:
    changed = ensure(
        "registration",
        api.self_service_enabled,
        settings.selfServiceEnabled,
        api.toggle_self_service,
    )
    changed |= ensure("yt-dlp", api.ytdlp, settings.ytDlp, lambda: api.update_ytdlp(settings.ytDlp))

    current = api.ai_settings()
    expected = overlay(current.model_dump(), {**settings.ai, "has_api_key": False})
    if difference(current.model_dump(), expected):
        # The mTLS tunnel needs no LLM key. Blank keys alone preserve old credentials.
        payload = {**expected, "clear_api_key": True}
        del payload["has_api_key"]
        api.update_ai(AiSettingsUpdate.model_validate(payload))
        if difference(api.ai_settings().model_dump(), expected):
            raise PinepodsApiError("PinePods did not apply AI settings")
        changed = True

    changed |= ensure(
        "download", api.downloads_enabled, settings.downloadsEnabled, api.toggle_downloads
    )
    changed |= ensure(
        "download metadata",
        api.download_metadata,
        settings.downloadMetadata,
        lambda: api.update_download_metadata(settings.downloadMetadata),
    )
    changed |= ensure(
        "Podping", api.podping, settings.podping, lambda: api.update_podping(settings.podping)
    )
    return changed
