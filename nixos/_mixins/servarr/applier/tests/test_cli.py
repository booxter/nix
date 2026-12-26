import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from servarr_config.cli import main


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
