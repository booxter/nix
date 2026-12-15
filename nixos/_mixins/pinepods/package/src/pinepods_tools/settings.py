from typing import Protocol

from config_reconcile import Object, difference, overlay
from pydantic import BaseModel, ConfigDict, StrictBool

from .api import PinepodsApi, PinepodsApiError
from .generated import AiSettingsUpdate


class ServerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    downloadsEnabled: StrictBool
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


class SettingsApi(Protocol):
    def downloads_enabled(self) -> bool: ...
    def toggle_downloads(self) -> None: ...
    def ai_settings(self) -> CurrentAI: ...
    def update_ai(self, request: AiSettingsUpdate) -> None: ...


class HttpSettingsApi(PinepodsApi):
    def toggle_downloads(self) -> None:
        self.request("POST", "enable_disable_downloads")

    def ai_settings(self) -> CurrentAI:
        return self.parse(AIResponse, self.request("GET", "ai_settings"), "ai_settings").settings

    def update_ai(self, request: AiSettingsUpdate) -> None:
        self.request("POST", "ai_settings", json=request.model_dump(exclude_unset=True))


def reconcile(api: SettingsApi, settings: ServerSettings) -> bool:
    current = api.ai_settings()
    expected = overlay(current.model_dump(), {**settings.ai, "has_api_key": False})
    changed = False
    if difference(current.model_dump(), expected):
        # The mTLS tunnel needs no LLM key. Blank keys alone preserve old credentials.
        payload = {**expected, "clear_api_key": True}
        del payload["has_api_key"]
        api.update_ai(AiSettingsUpdate.model_validate(payload))
        if difference(api.ai_settings().model_dump(), expected):
            raise PinepodsApiError("PinePods did not apply AI settings")
        changed = True

    if api.downloads_enabled() != settings.downloadsEnabled:
        # This operation is a toggle. Never retry it without a fresh read.
        api.toggle_downloads()
        if api.downloads_enabled() != settings.downloadsEnabled:
            raise PinepodsApiError("PinePods did not apply download settings")
        changed = True
    return changed
