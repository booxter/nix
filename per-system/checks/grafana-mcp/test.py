"""Exercise the real MCP package with dummy, loopback Grafana credentials."""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, ClassVar

CALLER_TOKEN = "0" * 64
GRAFANA_TOKEN = "dummy-grafana-only"
MCP_URL = "http://127.0.0.1:18765/mcp"
TOOLS = {
    "analyze_loki_labels",
    "list_loki_label_names",
    "list_loki_label_values",
    "list_prometheus_label_names",
    "list_prometheus_label_values",
    "list_prometheus_metric_metadata",
    "list_prometheus_metric_names",
    "query_loki_logs",
    "query_loki_patterns",
    "query_loki_stats",
    "query_prometheus",
    "query_prometheus_histogram",
}


class FakeGrafana(http.server.BaseHTTPRequestHandler):
    requests: ClassVar[list[tuple[str, str | None]]] = []

    def do_GET(self) -> None:
        self.requests.append((self.path, self.headers.get("Authorization")))
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/datasources/uid/fixture-loki":
            result = {
                "id": 1,
                "uid": "fixture-loki",
                "name": "Loki",
                "type": "loki",
                "url": "http://127.0.0.1:3100",
                "access": "proxy",
            }
        elif path.endswith("/loki/api/v1/label/host/values"):
            result = {"status": "success", "data": ["beast"]}
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


def rpc(payload: dict[str, Any], token: str | None = None) -> tuple[int, dict[str, Any]]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(MCP_URL, data=json.dumps(payload).encode(), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            raw = response.read().decode()
            event = next((line[6:] for line in raw.splitlines() if line.startswith("data: ")), raw)
            return response.status, json.loads(event) if event else {}
    except urllib.error.HTTPError as error:
        return error.code, {}


def test_mcp(command: list[str], credentials: Path, backend_port: int) -> None:
    service_token = credentials / "grafana-service-token"
    service_token.write_text(GRAFANA_TOKEN)
    token_file = credentials / "mcp-client-token"
    environment = {
        **os.environ,
        "GRAFANA_URL": f"http://127.0.0.1:{backend_port}",
        "GRAFANA_ORG_ID": "1",
        "GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE": str(service_token),
        "MCP_GRAFANA_SERVER_TOKEN_FILE": str(token_file),
    }

    for invalid in (None, "", "  \n", "0" * 63, "z" * 64):
        if invalid is not None:
            token_file.write_text(invalid)
        assert subprocess.run(command, env=environment, check=False, timeout=5).returncode != 0

    token_file.write_text(CALLER_TOKEN + "\n")
    with subprocess.Popen(command, env=environment) as process:
        try:
            initialize = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "read-only-check", "version": "1"},
                },
            }
            for _ in range(100):
                try:
                    assert rpc(initialize)[0] == 401
                    break
                except urllib.error.URLError:
                    assert process.poll() is None
                    time.sleep(0.1)
            else:
                msg = "MCP did not start"
                raise AssertionError(msg)

            assert rpc(initialize, "wrong")[0] == 401
            assert rpc(initialize, CALLER_TOKEN)[0] == 200
            rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}, CALLER_TOKEN)
            status, result = rpc(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                CALLER_TOKEN,
            )
            assert status == 200
            tools = result["result"]["tools"]
            assert {tool["name"] for tool in tools} == TOOLS
            assert all(tool["annotations"]["readOnlyHint"] for tool in tools)

            status, result = rpc(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "list_loki_label_values",
                        "arguments": {
                            "datasourceUid": "fixture-loki",
                            "labelName": "host",
                            "matcher": '{host="unapproved"}',
                            "startRfc3339": "now-1h",
                            "endRfc3339": "now",
                        },
                    },
                },
                CALLER_TOKEN,
            )
            assert status == 200
            assert not result["result"].get("isError")
            query = next(
                urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)["query"][0]
                for path, _ in FakeGrafana.requests
                if "/label/host/values" in path
            )
            assert 'host="unapproved"' in query
            assert 'host=~"beast|fana"' in query
            assert all(auth == f"Bearer {GRAFANA_TOKEN}" for _, auth in FakeGrafana.requests)
        finally:
            process.terminate()
            process.wait(timeout=15)


def main() -> None:
    backend = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeGrafana)
    thread = threading.Thread(target=backend.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as directory:
            test_mcp(sys.argv[1:], Path(directory), backend.server_port)
    finally:
        backend.shutdown()
        backend.server_close()
        thread.join()


if __name__ == "__main__":
    main()
