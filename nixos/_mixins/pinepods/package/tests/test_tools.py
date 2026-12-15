from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import httpx
import pytest
from argon2 import PasswordHasher
from pinepods_tools.api import PinepodsApi, PinepodsApiError
from pinepods_tools.cli import run_bootstrap
from pinepods_tools.credentials import prepare_key
from pinepods_tools.generated import CreateFirstAdminRequest
from pinepods_tools.service import PinepodsServiceError, bootstrap_admin

Response = tuple[int, object]


@dataclass
class ApiState:
    self_service: list[Response] = field(
        default_factory=lambda: [(200, {"status": False, "first_admin_created": False})]
    )
    create_response: Response = (200, {"message": "created", "user_id": 42})
    created_admins: list[dict[str, object]] = field(default_factory=list)
    keys: set[str] = field(default_factory=set)
    username: str = "admin"
    key_status: int = 401

    def next_status(self) -> Response:
        return self.self_service.pop(0) if len(self.self_service) > 1 else self.self_service[0]


@contextmanager
def api_server(state: ApiState) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            endpoint = urlsplit(self.path).path.removeprefix("/api/data/")
            if endpoint == "self_service_status":
                self.respond(*state.next_status())
            elif endpoint == "get_key" and self.headers.get("Authorization"):
                self.respond(200, {"status": "success", "retrieved_key": "login", "user_id": 42})
            elif self.headers.get("Api-Key") not in state.keys:
                self.respond(state.key_status, {})
            elif endpoint == "get_user":
                self.respond(200, {"status": "success", "retrieved_id": 42})
            elif endpoint == "user_details_id/42":
                self.respond(200, {"UserID": 42, "Username": state.username, "UseGravatar": False})
            elif endpoint == "ai_settings":
                self.respond(200, {})
            else:
                self.respond(404, {})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            payload = cast(dict[str, object], json.loads(self.rfile.read(length) or b"{}"))
            if urlsplit(self.path).path == "/api/data/create_first":
                state.created_admins.append(payload)
                response = state.create_response
            elif self.path == "/api/data/create_api_key" and self.headers.get("Api-Key") == "login":
                key = f"key-{len(state.keys)}"
                state.keys.add(key)
                response = (200, {"api_key": key})
            else:
                response = (404, {"error": "not found"})
            self.respond(*response)

        def respond(self, status: int, body: object) -> None:
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def api(base_url: str) -> tuple[httpx.Client, PinepodsApi]:
    client = httpx.Client(base_url=base_url)
    return client, PinepodsApi(client)


def test_bootstrap_waits_then_creates_typed_admin(tmp_path: Path) -> None:
    state = ApiState(
        self_service=[(503, {}), (200, {"status": False, "first_admin_created": False})]
    )
    email = tmp_path / "email"
    password = tmp_path / "password"
    email.write_text("admin@example.test\n", encoding="utf-8")
    password.write_text("secret\n", encoding="utf-8")
    (tmp_path / "configured").write_text("old-key")
    with api_server(state) as base_url:
        user_id = run_bootstrap(
            [
                "--url",
                base_url,
                "--username",
                "admin",
                "--full-name",
                "Admin User",
                "--email-file",
                str(email),
                "--password-file",
                str(password),
                "--api-key-file",
                str(tmp_path / "configured"),
                "--generated-key-file",
                str(tmp_path / "generated"),
                "--active-key-file",
                str(tmp_path / "active"),
            ],
            sleep=lambda _: None,
        )

    assert user_id == 42
    assert (tmp_path / "active").read_text() == (tmp_path / "generated").read_text() == "key-0"
    assert len(state.created_admins) == 1
    admin = state.created_admins[0]
    password_hash = admin.pop("password")
    assert isinstance(password_hash, str)
    assert PasswordHasher().verify(password_hash, "secret")
    assert admin == {
        "username": "admin",
        "fullname": "Admin User",
        "email": "admin@example.test",
    }


def test_prefer_configured_key_and_reuse_generated_key(tmp_path: Path) -> None:
    state = ApiState(keys={"configured", "generated"})
    generated = tmp_path / "generated"
    generated.write_text("generated")
    active = tmp_path / "active"
    owner = CreateFirstAdminRequest(
        username="admin", fullname="Admin", email="a@b", password="test"
    )
    with api_server(state) as url, httpx.Client(base_url=url) as client:
        prepare_key(client, owner, "configured", generated, active)
        assert active.read_text() == "configured"
        prepare_key(client, owner, "stale", generated, active)
        assert active.read_text() == "generated"
    assert state.keys == {"configured", "generated"}


@pytest.mark.parametrize(
    "state", [ApiState(keys={"other"}, username="other"), ApiState(key_status=503)]
)
def test_key_errors_do_not_create_credentials(tmp_path: Path, state: ApiState) -> None:
    owner = CreateFirstAdminRequest(
        username="admin", fullname="Admin", email="a@b", password="test"
    )
    before = state.keys.copy()
    with (
        api_server(state) as url,
        httpx.Client(base_url=url) as client,
        pytest.raises(PinepodsApiError),
    ):
        prepare_key(client, owner, "other", tmp_path / "generated", tmp_path / "active")
    assert state.keys == before
    assert not (tmp_path / "active").exists()


def test_bootstrap_is_idempotent_when_admin_exists() -> None:
    state = ApiState(self_service=[(200, {"status": False, "first_admin_created": True})])
    with api_server(state) as base_url:
        client, pinepods = api(base_url)
        with client:
            user_id = bootstrap_admin(
                pinepods,
                CreateFirstAdminRequest(
                    username="admin",
                    fullname="Admin User",
                    email="admin@example.test",
                    password="secret",
                ),
                timeout=0.2,
                sleep=lambda _: None,
            )
    assert user_id is None
    assert state.created_admins == []


def test_bootstrap_times_out_when_setup_api_stays_unavailable() -> None:
    state = ApiState(self_service=[(503, {})])
    with api_server(state) as base_url:
        client, pinepods = api(base_url)
        with client, pytest.raises(PinepodsServiceError, match="Timed out"):
            bootstrap_admin(
                pinepods,
                CreateFirstAdminRequest(
                    username="admin",
                    fullname="Admin User",
                    email="admin@example.test",
                    password="secret",
                ),
                timeout=0.2,
                sleep=time.sleep,
            )


def test_api_rejects_invalid_self_service_state() -> None:
    state = ApiState(self_service=[(200, {"status": False, "first_admin_created": "invalid"})])
    with api_server(state) as base_url:
        client, pinepods = api(base_url)
        with client, pytest.raises(PinepodsApiError, match="invalid self-service"):
            pinepods.self_service_status(timeout=1)
