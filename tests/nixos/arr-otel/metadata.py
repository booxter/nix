"""Serve delayed metadata over the test's real HTTPS connection."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class MetadataHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        fixtures = json.loads(Path("/etc/arr-otel-fixtures.json").read_text())
        fixture = fixtures.get(urlsplit(self.path).path)

        # A visible upstream wait lets the test verify which span owns the latency.
        time.sleep(0.3)
        if fixture is None:
            status = 404
            body = json.dumps({"message": "Metadata not found"}).encode()
        else:
            status = 200
            body = Path(fixture).read_bytes()

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


ThreadingHTTPServer(("127.0.0.1", 18080), MetadataHandler).serve_forever()
