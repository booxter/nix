import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from aurral_config.cli import run
from config_reconcile import Object, overlay


class Server:
    def __init__(self) -> None:
        self.new = True
        self.proxy = True
        self.settings: Object = {"dateTimeFormat": "browser"}
        self.folders = ["/other"]
        self.plugin: Object = {
            "id": "lidarr",
            "enabled": False,
            "priority": 10,
            "settings": {"rootFolder": "/keep"},
        }
        self.source = False
        self.safe = False
        self.ignore = ""
        self.writes = 0

    def get(self, path: str) -> Object:
        if path == "/api/health/bootstrap":
            return {"onboardingRequired": self.new, "proxyAuthEnabled": self.proxy}
        if path == "/api/settings":
            return self.settings
        if path == "/api/library/files/read-only-folders":
            return {"folders": [{"path": p, "readable": True} for p in self.folders]}
        if path == "/api/plugins":
            capabilities = [{"key": "downloadSource", "enabled": self.source}]
            return {
                "safeMode": self.safe,
                "plugins": [{**self.plugin, "capabilities": capabilities}],
            }
        return {"status": "ok"}

    def write(self, path: str, body: Object) -> None:
        self.writes += 1
        if path == self.ignore:
            return
        if path == "/api/onboarding/complete":
            self.new = False
        elif path == "/api/settings":
            self.settings = overlay(self.settings, body)
        elif path == "/api/library/files/read-only-folders":
            self.folders.append(str(body["path"]))
        elif path == "/api/plugins/lidarr":
            self.plugin = overlay(self.plugin, body)
            if "capabilities" in body:
                self.source = body["capabilities"] == {"downloadSource": True}


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[Server, str]]:
    state = Server()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.respond(state.get(self.path))

        def do_POST(self) -> None:
            state.write(self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.respond({})

        do_PUT = do_POST

        def respond(self, data: Object) -> None:
            if self.headers.get("X-Api-Key") != "server-key":
                self.send_error(401, "sensitive response")
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    (tmp_path / "api-key").write_text("server-key")
    (tmp_path / "ticketmaster").write_text("ticket-secret")
    (tmp_path / "lidarr").write_text("lidarr-secret")
    (tmp_path / "config").write_text(
        json.dumps(
            {
                "settings": {"integrations": {"ticketmaster": {"searchRadiusMiles": 50}}},
                "downloadFolderPath": "/flows",
                "libraryRoots": ["/music"],
                "lidarrUrl": "http://localhost:8686",
                "enabled": True,
                "priority": 30,
                "lidarr": {},
            }
        )
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = threading.Thread(target=http.serve_forever)
        thread.start()
        try:
            yield state, f"http://127.0.0.1:{http.server_port}/api/"
        finally:
            http.shutdown()
            thread.join()


def test_bootstrap_rotation_and_idempotence(server: tuple[Server, str], tmp_path: Path) -> None:
    state, url = server
    run(url, tmp_path / "config", tmp_path)
    assert not state.new
    assert state.folders == ["/other", "/music"]
    assert state.settings["dateTimeFormat"] == "browser"
    assert state.settings["integrations"] == {
        "ticketmaster": {"searchRadiusMiles": 50, "apiKey": "ticket-secret"}
    }
    assert state.plugin["enabled"] and state.source
    assert state.plugin["priority"] == 30
    writes = state.writes
    run(url, tmp_path / "config", tmp_path)
    assert state.writes == writes

    (tmp_path / "lidarr").write_text("new-key")
    run(url, tmp_path / "config", tmp_path)
    assert state.plugin["settings"] == {
        "rootFolder": "/keep",
        "url": "http://localhost:8686",
        "apiKey": "new-key",
    }


@pytest.mark.parametrize(
    "path",
    [
        "/api/onboarding/complete",
        "/api/settings",
        "/api/library/files/read-only-folders",
        "/api/plugins/lidarr",
    ],
)
def test_ignored_writes_fail(server: tuple[Server, str], tmp_path: Path, path: str) -> None:
    state, url = server
    state.ignore = path
    with pytest.raises(SystemExit, match="Aurral"):
        run(url, tmp_path / "config", tmp_path)


def test_refuses_unprotected_setup(server: tuple[Server, str], tmp_path: Path) -> None:
    state, url = server
    state.proxy = False
    with pytest.raises(SystemExit, match="proxy authentication"):
        run(url, tmp_path / "config", tmp_path)
    assert not state.writes


def test_does_not_override_safe_mode(server: tuple[Server, str], tmp_path: Path) -> None:
    state, url = server
    state.safe = True
    with pytest.raises(SystemExit, match="safe mode"):
        run(url, tmp_path / "config", tmp_path)
    assert not state.plugin["enabled"]


def test_auth_failure_redacts_response(server: tuple[Server, str], tmp_path: Path) -> None:
    state, url = server
    (tmp_path / "api-key").write_text("wrong-key")
    with pytest.raises(SystemExit, match="401") as error:
        run(url, tmp_path / "config", tmp_path)
    assert not state.writes
    assert "sensitive" not in str(error.value)
    assert "wrong-key" not in str(error.value)


def test_invalid_config_redacts_input(server: tuple[Server, str], tmp_path: Path) -> None:
    state, url = server
    path = tmp_path / "config"
    config = json.loads(path.read_text())
    config["settings"]["qualityProfile"] = {"cutoff": "sensitive"}
    path.write_text(json.dumps(config))
    with pytest.raises(SystemExit, match="ValidationError") as error:
        run(url, path, tmp_path)
    assert "sensitive" not in str(error.value)
    assert not state.writes
