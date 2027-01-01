"""Exercise the MCP server through the HTTPS endpoint and the actual media APIs."""

import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ENDPOINT = "https://arr-mcp.test"
TOKEN = "synthetic-mcp-fixture-token-not-a-real-secret"
KEY = "reflink-test-api-key"


def upstream(port, path):
    request = Request(
        f"http://127.0.0.1:{port}/api/v3/{path}",
        headers={"X-Api-Key": KEY},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def http(path, payload=None, *, token=TOKEN, headers=None):
    request_headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token is not None:
        request_headers["Authorization"] = f"Bearer {token}"
    request_headers.update(headers or {})
    req = Request(
        ENDPOINT + path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers=request_headers,
    )
    try:
        with urlopen(req, timeout=90) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def rpc(method, params=None, *, token=TOKEN, headers=None):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    status, response_headers, body = http("/mcp", payload, token=token, headers=headers)
    assert status == 200, (method, status, body)
    return json.loads(body), response_headers


def call(name, arguments=None, *, headers):
    payload, _ = rpc("tools/call", {"name": name, "arguments": arguments or {}}, headers=headers)
    assert "error" not in payload, (name, payload)
    result = payload["result"]
    assert not result.get("isError"), (name, result)
    return result["structuredContent"]


def main():
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "arr-mcp-nixos-test", "version": "1"},
        },
    }
    assert http("/mcp", init, token=None)[0] == 401
    assert http("/mcp", init, token="invalid")[0] == 401
    assert http(f"/mcp?token={TOKEN}", init, token=None)[0] == 401
    for path in ("/", "/setup", "/api/v1", "/healthz", "/mcp/", "/mcp/anything"):
        assert http(path)[0] == 404, path

    status, response_headers, body = http("/mcp", init)
    assert status == 200, body
    initialized = json.loads(body)["result"]
    assert initialized["serverInfo"]["name"]
    headers = {"MCP-Protocol-Version": initialized["protocolVersion"]}
    if response_headers.get("MCP-Session-Id"):
        headers["MCP-Session-Id"] = response_headers["MCP-Session-Id"]
    assert http("/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=headers)[
        0
    ] in (200, 202, 204)
    listed, _ = rpc("tools/list", headers=headers)
    tools = {tool["name"] for tool in listed["result"]["tools"]}
    assert {"get_stack_health", "get_library", "get_media_details"} <= tools

    health = call("get_stack_health", headers=headers)
    services = {entry["service"]: entry for entry in health["services"]}
    assert set(services) == {"radarr", "sonarr", "jellyfin"}, services
    assert all(service["ok"] for service in services.values()), services

    lib = call("get_library", {"detail": "full"}, headers=headers)
    items = {item["acquisition"]["service"]: item for item in lib["items"] if "acquisition" in item}
    assert set(items) == {"radarr", "sonarr"}, lib
    assert all(
        item["presence"] == "both" and item["acquisition"]["hasFile"] for item in items.values()
    ), items
    radarr = items["radarr"]
    sonarr = items["sonarr"]
    for service, item in items.items():
        detail = call(
            "get_media_details",
            {"service": service, "id": item["acquisition"]["id"], "detail": "full"},
            headers=headers,
        )
        assert detail["path"] and detail["sizeBytes"] > 0, detail
        if service == "sonarr":
            assert detail["episodes"][0]["hasFile"], detail
    jf = call(
        "get_media_details",
        {"service": "jellyfin", "id": radarr["playback"]["itemId"], "detail": "full"},
        headers=headers,
    )
    assert jf["ids"]["tmdb"] == 1 and jf["path"] and jf["sizeBytes"] > 0, jf

    # Attempt writes directly, even if omitted from tools/list. No preview,
    # mutation or queued search should follow a read-only caller's request.
    before = {
        7878: upstream(7878, "movie"),
        8989: upstream(8989, "series"),
    }
    for service, item in (("radarr", radarr), ("sonarr", sonarr)):
        denied, _ = rpc(
            "tools/call",
            {
                "name": "update_media",
                "arguments": {
                    "service": service,
                    "id": item["acquisition"]["id"],
                    "monitored": True,
                },
            },
            headers=headers,
        )
        assert "error" in denied or denied["result"].get("isError"), denied
    for port, path in ((7878, "movie"), (8989, "series")):
        after = upstream(port, path)
        assert [(row["id"], row["monitored"]) for row in before[port]] == [
            (row["id"], row["monitored"]) for row in after
        ]

    denied, _ = rpc(
        "tools/call",
        {
            "name": "set_watched",
            "arguments": {
                "item_id": radarr["playback"]["itemId"],
                "watched": True,
            },
        },
        headers=headers,
    )
    assert "error" in denied or denied["result"].get("isError"), denied
    # Use a fresh direct server read rather than the MCP library cache.
    token = Path("/run/jellyfin-test-user-token").read_text()
    authorization = (
        'MediaBrowser Client="MCP test", Device="Test", DeviceId="mcp-test", Version="1"'
        f', Token="{token}"'
    )
    request = Request(
        f"http://127.0.0.1:8096/Items/{radarr['playback']['itemId']}",
        headers={"Authorization": authorization},
    )
    with urlopen(request, timeout=30) as response:
        assert not json.load(response)["UserData"]["Played"]


if __name__ == "__main__":
    main()
