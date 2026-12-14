import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from jellyfin_config.cli import main


def test_preview_apply_and_auth_failure(tmp_path: Path) -> None:
    live = {"ServerName": "Original", "EnableMetrics": True}

    starting = True

    class Server(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal starting
            if starting:
                starting = False
                self.send_error(404)
                return
            if self.headers.get("Authorization") != 'MediaBrowser Token="test-key"':
                self.send_error(403)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(live).encode())

        def do_POST(self) -> None:
            if self.headers.get("Authorization") != 'MediaBrowser Token="test-key"':
                self.send_error(403)
                return
            live.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

    config = tmp_path / "declared.json"
    config.write_text('{"settings":{"/System/Configuration":{"ServerName":"Declared"}}}')
    settings = tmp_path / "settings.json"
    settings.write_text("test-key")
    with ThreadingHTTPServer(("127.0.0.1", 0), Server) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            args = [
                "--config",
                str(config),
                "--api-key",
                str(settings),
                "--url",
                f"http://127.0.0.1:{server.server_port}",
            ]
            assert main([*args, "--check"]) == 2
            assert live["ServerName"] == "Original"
            assert main(args) == 0
            assert live == {"ServerName": "Declared", "EnableMetrics": True}
            assert main([*args, "--check"]) == 0
            settings.write_text("wrong-key")
            assert main(args) == 1
        finally:
            server.shutdown()
            thread.join()
