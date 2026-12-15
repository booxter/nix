from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Protocol

import httpx
from config_reconcile import Object, difference
from pydantic import BaseModel, ConfigDict, StrictBool
from pydantic.alias_generators import to_camel

from .api import PinepodsApi, PinepodsApiError
from .cli import api_client
from .generated import (
    AdSkipAutoActivateRequest,
    AutoAdDetectRequest,
    AutoDownloadRequest,
    AutoDownloadStatusRequest,
    AutoDownloadStatusResponse,
    AutoTranscribeRequest,
    GetUserResponse,
    PodcastListResponse,
)
from .service import read_secret


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel)

    auto_download: StrictBool
    # Apply the approval policy before enabling detection.
    ad_skip_auto_activate: StrictBool
    auto_transcribe: StrictBool
    auto_ad_detect: StrictBool


class Enabled(BaseModel):
    enabled: StrictBool


class SubscriptionApi(Protocol):
    def user_id(self) -> int: ...
    def downloads_enabled(self) -> bool: ...
    def podcasts(self, user_id: int) -> list[int]: ...
    def read(self, ids: AutoDownloadStatusRequest, setting: str) -> bool: ...
    def write(self, ids: AutoDownloadStatusRequest, setting: str, enabled: bool) -> None: ...


class HttpSubscriptionApi(PinepodsApi):
    def user_id(self) -> int:
        response = self.request("GET", "get_user")
        return self.parse(GetUserResponse, response, "get_user").retrieved_id

    def podcasts(self, user_id: int) -> list[int]:
        endpoint = f"return_pods/{user_id}"
        result = self.parse(PodcastListResponse, self.request("GET", endpoint), endpoint)
        return [podcast.podcastid for podcast in result.pods]

    def read(self, ids: AutoDownloadStatusRequest, setting: str) -> bool:
        if setting == "auto_download":
            endpoint = "get_auto_download_status"
            result = self.request("POST", endpoint, json=ids.model_dump())
            return self.parse(AutoDownloadStatusResponse, result, endpoint).auto_download

        endpoint = f"get_{setting}"
        result = self.request("GET", endpoint, params=ids.model_dump())
        return self.parse(Enabled, result, endpoint).enabled

    def write(self, ids: AutoDownloadStatusRequest, setting: str, enabled: bool) -> None:
        if setting == "auto_download":
            request = AutoDownloadRequest(**ids.model_dump(), auto_download=enabled)
            self.request("POST", "enable_auto_download", json=request.model_dump())
            return

        model: type[BaseModel] = {
            "ad_skip_auto_activate": AdSkipAutoActivateRequest,
            "auto_transcribe": AutoTranscribeRequest,
            "auto_ad_detect": AutoAdDetectRequest,
        }[setting]
        payload = model(**ids.model_dump(), enabled=enabled)
        self.request("POST", f"adjust_{setting}", json=payload.model_dump())


def enforce(api: SubscriptionApi, policy: Policy) -> int:
    user_id = api.user_id()
    if policy.auto_download and not api.downloads_enabled():
        raise PinepodsApiError("PinePods global downloads are disabled")

    podcasts = api.podcasts(user_id)
    desired = policy.model_dump()
    for podcast_id in podcasts:
        ids = AutoDownloadStatusRequest(user_id=user_id, podcast_id=podcast_id)
        try:
            current: Object = {name: api.read(ids, name) for name in desired}
            for name in difference(current, desired):
                api.write(ids, name, desired[name])
                if api.read(ids, name) != desired[name]:
                    raise PinepodsApiError(f"PinePods did not apply {name}")
        except PinepodsApiError as error:
            raise PinepodsApiError(f"Podcast {podcast_id}: {error}") from error
    return len(podcasts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Enable automatic processing for subscriptions")
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--policy-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        api_key = read_secret(Path(args.api_key_file))
        if not api_key:
            raise PinepodsApiError("PinePods API key is empty")
        policy = Policy.model_validate_json(args.policy_file.read_bytes())
        with api_client(args.url) as client:
            count = enforce(HttpSubscriptionApi(client, api_key), policy)
    except (PinepodsApiError, OSError, ValueError, httpx.InvalidURL) as error:
        print(f"PinePods subscription enforcement failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"Checked {count} PinePods subscriptions")
