import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from radarr_movie_profiles.cli import main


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


def test_movie_assignments_require_a_complete_response(tmp_path: Path) -> None:
    profiles = [
        {"id": 7, "name": "Default HD"},
        {"id": 19, "name": "Family HD"},
        {"id": 8, "name": "Default HD or Worse"},
        {"id": 20, "name": "Family HD or Worse"},
    ]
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

    key = tmp_path / "key"
    key.write_text("fixture")
    with serve(Handler) as url:
        args = ["--url", url, "--api-key-file", str(key), "--root", "/family"]
        assert main([*args, "--check"]) == 2
        payload = b" \n[]"
        assert main(args) == 0
        for invalid in (complete[:-1], b"{}", b"[] trailing", b"[{}]"):
            payload = invalid
            assert main(args) == 1
        assert not writes

        payload = complete
        assert main(args) == 1  # The server ignored both assignments.
        assert writes == [
            {"movieIds": [1], "qualityProfileId": 19},
            {"movieIds": [2], "qualityProfileId": 7},
        ]
