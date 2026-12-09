"""Serve delayed metadata over the test's real HTTPS connection."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class MetadataHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        fixtures = json.loads(Path("/etc/arr-otel-fixtures.json").read_text())
        request = urlsplit(self.path)
        route = request.path
        if route == "/api":
            query = parse_qs(request.query)
            if query.get("apikey") != ["fedcba9876543210fedcba9876543210"]:
                self.send_error(401)
                return
            query_type = query.get("t", [""])[0]
            route += f"?t={query_type}"
        fixture = fixtures.get(route)

        # A visible upstream wait lets the test verify which span owns the latency.
        time.sleep(0.3)
        if fixture is None:
            status = 404
            body = json.dumps({"message": "Metadata not found"}).encode()
        else:
            status = 200
            body = Path(fixture).read_bytes()

        self.send_response(status)
        content_type = (
            "application/xml" if fixture and fixture.endswith(".xml") else "application/json"
        )
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


ThreadingHTTPServer(("127.0.0.1", 18080), MetadataHandler).serve_forever()
