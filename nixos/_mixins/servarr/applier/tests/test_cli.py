import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx
import pytest
from servarr_config.api import Client
from servarr_config.cli import main
from servarr_config.model import MovieProfiles
from servarr_config.reconcile import reconcile_movies


@contextmanager
def serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def test_movie_assignments_require_a_complete_response() -> None:
    profiles = [{"id": 7, "name": "HD"}, {"id": 19, "name": "Family"}]
    policy = MovieProfiles(root=Path("/family"), variants={"HD": "Family"})
    movies = [
        {"id": 1, "path": "/family/Фильм", "qualityProfileId": 7, "overview": "x" * 100_000},
        {"id": 2, "path": "/family-archive/Movie", "qualityProfileId": 19},
        {"id": 3, "path": "/family/Other", "qualityProfileId": 42},
    ]
    complete = json.dumps(movies, ensure_ascii=False).encode()
    payload = complete
    writes = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            if self.path == "/qualityprofile":
                self.wfile.write(json.dumps(profiles).encode())
            else:
                self.wfile.write(payload)

        def do_PUT(self) -> None:
            writes.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

    with serve(Handler) as url, httpx.Client(base_url=url, trust_env=False) as http:
        api = Client(http)
        assert reconcile_movies(api, policy, check=True) == 2
        payload = b" \n[]"
        assert reconcile_movies(api, policy, check=True) == 0

        for invalid in (complete[:-1], b"{}", b"[] trailing", b"[{}]"):
            payload = invalid
            with pytest.raises(ValueError):
                reconcile_movies(api, policy, check=False)
        assert not writes


def test_local_service(tmp_path: Path) -> None:
    live = {"id": 9, "renameMovies": False}

    starting = True

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal starting
            if starting:
                starting = False
                self.send_error(503)
                return
            if self.headers.get("X-Api-Key") != "key":
                self.send_error(403)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(live).encode())

        def do_PUT(self) -> None:
            if self.path != "/api/v3/config/naming/9":
                self.send_error(404)
                return
            live.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(202)
            self.end_headers()

    key = tmp_path / "key"
    key.write_text("key")
    schema = tmp_path / "schema"
    schema.write_text(
        json.dumps(
            {
                "prefix": "/api/v3/",
                "resources": {"config/naming": "Naming"},
                "definitions": {"Naming": {"properties": {"renameMovies": {}}}},
            }
        )
    )
    config = tmp_path / "config"
    config.write_text(json.dumps({"settings": {"naming": {"renameMovies": True}}}))
    with serve(Handler) as url:
        args = [
            "--api-key",
            str(key),
            "--config",
            str(config),
            "--schema",
            str(schema),
            "--state",
            str(tmp_path / "state"),
            "--url",
            url,
        ]
        assert main([*args, "--check"]) == 2
        assert main([*args, "--export"]) == 0
        assert not live["renameMovies"]
        assert main(args) == 0
        assert live["renameMovies"]
        assert main([*args, "--check"]) == 0
        key.write_text("wrong")
        assert main(args) == 1
