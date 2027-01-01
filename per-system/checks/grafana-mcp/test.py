"""Exercise the packaged MCP server against a loopback Grafana stand-in."""

import json
import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import requests
from pytest_httpserver import HTTPServer

COMMAND: list[str] = json.loads(os.environ["MCP_COMMAND"])
MCP_URL = os.environ["MCP_URL"]
CALLER_TOKEN = "0" * 64
GRAFANA_TOKEN = "dummy-grafana-only"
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


def rpc(method: str, params: dict[str, Any], token: str | None = CALLER_TOKEN) -> requests.Response:
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    payload = {"jsonrpc": "2.0", "method": method, "params": params}
    if not method.startswith("notifications/"):
        payload["id"] = 1
    return requests.post(MCP_URL, headers=headers, json=payload, timeout=5)


def result(method: str, **params: Any) -> dict[str, Any]:
    response = rpc(method, params)
    response.raise_for_status()
    # Streamable HTTP can return a single JSON response or an SSE event.
    for line in response.text.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])["result"]
    return response.json()["result"]


@pytest.fixture
def environment(tmp_path: Path, httpserver: HTTPServer) -> dict[str, str]:
    service_token = tmp_path / "grafana-service-token"
    service_token.write_text(GRAFANA_TOKEN)
    return {
        **os.environ,
        "GRAFANA_URL": httpserver.url_for("/"),
        "GRAFANA_ORG_ID": "1",
        "GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE": str(service_token),
        "MCP_GRAFANA_SERVER_TOKEN_FILE": str(tmp_path / "mcp-client-token"),
    }


@pytest.mark.parametrize("token", [None, "", "  \n", "0" * 63, "z" * 64])
def test_invalid_credential_prevents_startup(
    environment: dict[str, str], token: str | None
) -> None:
    if token is not None:
        Path(environment["MCP_GRAFANA_SERVER_TOKEN_FILE"]).write_text(token)
    assert subprocess.run(COMMAND, env=environment, check=False, timeout=5).returncode != 0


def initialize(process: subprocess.Popen[bytes]) -> None:
    for _ in range(100):
        try:
            result(
                "initialize",
                protocolVersion="2025-03-26",
                capabilities={},
                clientInfo={"name": "read-only-check", "version": "1"},
            )
            break
        except requests.ConnectionError:
            assert process.poll() is None
            time.sleep(0.1)
    else:
        pytest.fail("MCP did not start")

    rpc("notifications/initialized", {}).raise_for_status()


@pytest.fixture
def server(environment: dict[str, str]) -> Iterator[None]:
    Path(environment["MCP_GRAFANA_SERVER_TOKEN_FILE"]).write_text(CALLER_TOKEN + "\n")
    with subprocess.Popen(COMMAND, env=environment) as process:
        try:
            initialize(process)
            yield
        finally:
            process.terminate()
            process.wait(timeout=15)


@pytest.mark.usefixtures("server")
@pytest.mark.parametrize("token", [None, "wrong"])
def test_caller_authentication(token: str | None) -> None:
    assert rpc("initialize", {}, token=token).status_code == 401
    assert rpc("tools/list", {}, token=token).status_code == 401


@pytest.mark.usefixtures("server")
def test_read_only_tools() -> None:
    tools = result("tools/list")["tools"]
    assert {tool["name"] for tool in tools} == TOOLS
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)


@pytest.mark.usefixtures("server")
def test_loki_scope_and_service_credentials(httpserver: HTTPServer) -> None:
    labels = "/api/datasources/proxy/uid/fixture-loki/loki/api/v1/label/host/values"
    httpserver.expect_request("/api/datasources/uid/fixture-loki").respond_with_json(
        {
            "id": 1,
            "uid": "fixture-loki",
            "name": "Loki",
            "type": "loki",
            "url": "http://127.0.0.1:3100",
            "access": "proxy",
        }
    )
    httpserver.expect_request(labels).respond_with_json({"status": "success", "data": ["beast"]})

    response = result(
        "tools/call",
        name="list_loki_label_values",
        arguments={
            "datasourceUid": "fixture-loki",
            "labelName": "host",
            "matcher": '{host="unapproved"}',
            "startRfc3339": "now-1h",
            "endRfc3339": "now",
        },
    )
    assert not response.get("isError")
    query = next(request.args["query"] for request, _ in httpserver.log if request.path == labels)
    assert 'host="unapproved"' in query
    assert 'host=~"beast|fana"' in query
    for request, _ in httpserver.log:
        assert request.headers["Authorization"] == f"Bearer {GRAFANA_TOKEN}"
