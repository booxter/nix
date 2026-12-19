from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pinepods_tools.api import PinepodsApiError
from pinepods_tools.settings import HttpSettingsApi, ServerSettings, reconcile
from pinepods_tools.subscriptions import HttpSubscriptionApi, Policy, enforce


def policy() -> Policy:
    return Policy.model_validate(
        {
            "autoDownload": True,
            "autoTranscribe": True,
            "autoAdDetect": True,
            "adSkipAutoActivate": False,
        }
    )


def server_settings() -> ServerSettings:
    return ServerSettings.model_validate(
        {
            "downloadsEnabled": True,
            "selfServiceEnabled": False,
            "podping": {"enabled": False},
            "ytDlp": {"auto_update": False, "channel": "stable"},
            "downloadMetadata": {
                "folder_cover": False,
                "episode_cover": False,
                "metadata_sidecar": False,
                "metadata_format": "both",
                "metadata_subfolder": True,
            },
            "ai": {"llm_backend": "remote", "llm_model": "new"},
        }
    )


@dataclass
class State:
    registration: bool = True
    podping: bool = True
    ytdlp: dict[str, object] = field(
        default_factory=lambda: {"auto_update": True, "channel": "nightly"}
    )
    metadata: dict[str, object] = field(
        default_factory=lambda: {
            **server_settings().downloadMetadata.model_dump(),
            "episode_cover": True,
        }
    )
    ai: dict[str, object] = field(
        default_factory=lambda: {
            "transcription_model": "tiny",
            "whisper_device": "cuda",
            "whisper_compute_type": "float16",
            "llm_backend": "local",
            "llm_model": None,
            "llm_url": None,
            "has_api_key": True,
        }
    )
    ignored: str | None = None
    podcasts: dict[int, dict[str, bool]] = field(default_factory=dict)
    writes: list[tuple[int, str]] = field(default_factory=list)
    downloads: object = True
    invalid_pods: bool = False
    invalid_setting: bool = False

    def update_server(self, endpoint: str, body: dict[str, object]) -> None:
        self.writes.append((0, endpoint))
        if self.ignored == endpoint:
            return
        if endpoint == "enable_disable_self_service":
            self.registration = not self.registration
            return
        if endpoint == "update_services/podping":
            self.podping = bool(body["enabled"])
            return
        if endpoint == "ytdlp_settings":
            self.ytdlp = body
            return
        if endpoint == "download_metadata_settings":
            self.metadata = body
            return
        if endpoint == "enable_disable_downloads":
            self.downloads = not self.downloads
            return
        if body.pop("clear_api_key", False):
            self.ai["has_api_key"] = False
        self.ai.update({"whisper_device": "cpu", "whisper_compute_type": "int8"})
        self.ai.update(body)

    def list_podcasts(self) -> object:
        if self.invalid_pods:
            return "invalid"
        return [
            {
                "podcastid": p,
                "podcastname": "sample",
                "feedurl": "local:///sample",
                "explicit": False,
                "is_favorite": False,
                "is_video": False,
                "play_count": 0,
                "unplayed_count": 0,
            }
            for p in self.podcasts
        ]


@contextmanager
def server(state: State) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlsplit(self.path)
            endpoint = path.path.removeprefix("/api/data/")
            responses = {
                "get_user": {"status": "success", "retrieved_id": 2},
                "download_status": state.downloads,
                "admin_self_service_status": {
                    "status": state.registration,
                    "first_admin_created": True,
                },
                "update_services": {"podping": {"enabled": state.podping, "client": {}}},
                "ytdlp_settings": {"settings": {**state.ytdlp, "last_result": "ok"}},
                "download_metadata_settings": state.metadata,
                "ai_settings": {"settings": state.ai},
            }
            if self.headers.get("Api-Key") != "secret":
                self.respond(401, {})
            elif endpoint in responses:
                self.respond(200, responses[endpoint])
            elif endpoint == "return_pods/2":
                self.respond(200, {"pods": state.list_podcasts()})
            elif endpoint.startswith("get_"):
                params = parse_qs(path.query)
                if params.get("user_id") != ["2"]:
                    self.respond(403, {})
                    return
                podcast = int(params["podcast_id"][0])
                enabled: object = state.podcasts[podcast][endpoint[4:]]
                self.respond(200, {"enabled": "invalid" if state.invalid_setting else enabled})
            else:
                self.respond(404, {})

        def do_PUT(self) -> None:
            if self.path != "/api/data/update_services/podping":
                self.respond(404, {})
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.update_server("update_services/podping", body)
            self.respond(200, {})

        def do_POST(self) -> None:
            endpoint = urlsplit(self.path).path.removeprefix("/api/data/")
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            global_setting = endpoint in {
                "ai_settings",
                "enable_disable_downloads",
                "enable_disable_self_service",
                "ytdlp_settings",
                "download_metadata_settings",
            }
            if self.headers.get("Api-Key") != "secret" or (
                not global_setting and body["user_id"] != 2
            ):
                self.respond(403, {})
                return
            if global_setting:
                state.update_server(endpoint, body)
                self.respond(200, {})
                return
            podcast = body["podcast_id"]
            if endpoint == "get_auto_download_status":
                self.respond(200, {"auto_download": state.podcasts[podcast]["auto_download"]})
                return
            setting = "auto_download" if endpoint == "enable_auto_download" else endpoint[7:]
            state.podcasts[podcast][setting] = body.get("auto_download", body.get("enabled"))
            state.writes.append((podcast, setting))
            self.respond(200, {"detail": "updated"})

        def respond(self, status: int, body: object) -> None:
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()


def test_server_settings_preserve_whisper_and_repair_drift() -> None:
    state = State(downloads=False)
    settings = server_settings()
    with server(state) as url, httpx.Client(base_url=url, trust_env=False) as client:
        api = HttpSettingsApi(client, "secret")
        assert reconcile(api, settings)
        assert state.downloads
        assert not state.registration
        assert not state.podping
        assert state.ytdlp == {"auto_update": False, "channel": "stable"}
        assert state.metadata == settings.downloadMetadata.model_dump()
        assert state.ai["llm_model"] == "new"
        assert not state.ai["has_api_key"]
        assert state.ai["whisper_device"] == "cuda"
        assert state.ai["whisper_compute_type"] == "float16"
        assert state.ai["transcription_model"] == "tiny"
        state.writes.clear()
        assert not reconcile(api, settings)
        assert not state.writes
        state.ai["has_api_key"] = True
        assert reconcile(api, settings)
        assert not state.ai["has_api_key"]


@pytest.mark.parametrize(
    "ignored",
    [
        "ai_settings",
        "enable_disable_downloads",
        "enable_disable_self_service",
        "update_services/podping",
        "ytdlp_settings",
        "download_metadata_settings",
    ],
)
def test_ignored_writes_fail_without_repeating_toggle(ignored: str) -> None:
    state = State(downloads=False, ignored=ignored)
    with (
        server(state) as url,
        httpx.Client(base_url=url, trust_env=False) as client,
        pytest.raises(PinepodsApiError, match="did not apply"),
    ):
        reconcile(HttpSettingsApi(client, "secret"), server_settings())
    assert state.writes.count((0, ignored)) == 1


def settings() -> dict[str, bool]:
    return {
        "auto_download": False,
        "auto_transcribe": False,
        "auto_ad_detect": False,
        "ad_skip_auto_activate": True,
    }


def test_enforces_new_subscriptions_and_is_idempotent() -> None:
    state = State(podcasts={10: settings()})
    expected = {
        "auto_download": True,
        "auto_transcribe": True,
        "auto_ad_detect": True,
        "ad_skip_auto_activate": False,
    }
    with server(state) as url, httpx.Client(base_url=url, trust_env=False) as client:
        api = HttpSubscriptionApi(client, "secret")
        assert enforce(api, policy()) == 1
        assert state.podcasts[10] == expected
        assert len(state.writes) == 4
        assert enforce(api, policy()) == 1
        assert len(state.writes) == 4
        state.podcasts[11] = settings()
        state.podcasts[10]["ad_skip_auto_activate"] = True
        assert enforce(api, policy()) == 2
        assert state.podcasts[10] == expected
        assert state.podcasts[11] == expected
        assert len(state.writes) == 9
        state.downloads = False
        disabled = policy().model_copy(update={"auto_download": False, "auto_ad_detect": False})
        assert enforce(api, disabled) == 2
        assert not state.podcasts[10]["auto_download"]
        assert not state.podcasts[11]["auto_ad_detect"]


@pytest.mark.parametrize("downloads", [False, "true", None])
def test_disabled_or_invalid_global_downloads_fail(downloads: object) -> None:
    state = State(podcasts={10: settings()}, downloads=downloads)
    with (
        server(state) as url,
        httpx.Client(base_url=url, trust_env=False) as client,
        pytest.raises(PinepodsApiError, match="download"),
    ):
        enforce(HttpSubscriptionApi(client, "secret"), policy())
    assert not state.writes


def test_bad_key_fails_without_disclosing_key() -> None:
    with (
        server(State()) as url,
        httpx.Client(base_url=url, trust_env=False) as client,
        pytest.raises(PinepodsApiError) as error,
    ):
        enforce(HttpSubscriptionApi(client, "wrong secret"), policy())
    assert "wrong secret" not in str(error.value)


@pytest.mark.parametrize("invalid_pods", [True, False])
def test_invalid_podcast_or_setting_fails(invalid_pods: bool) -> None:
    podcast_settings = settings()
    podcast_settings["auto_download"] = True
    state = State(
        podcasts={10: podcast_settings},
        invalid_pods=invalid_pods,
        invalid_setting=not invalid_pods,
    )
    with (
        server(state) as url,
        httpx.Client(base_url=url, trust_env=False) as client,
        pytest.raises(PinepodsApiError, match="Invalid PinePods response"),
    ):
        enforce(HttpSubscriptionApi(client, "secret"), policy())
    assert not state.writes
