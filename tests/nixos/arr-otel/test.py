# ruff: noqa: F821
# The NixOS test driver provides machine and subtest.

import base64
import json
import shlex
import time
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

API_KEY = "arr-otel-api-key"
INDEXER_API_KEY = "fedcba9876543210fedcba9876543210"
PARENT_ID = "0123456789abcdef"


@dataclass(frozen=True)
class Service:
    name: str
    port: int
    api_version: int


SONARR = Service("sonarr", 8989, 3)
RADARR = Service("radarr", 7878, 3)
LIDARR = Service("lidarr", 8686, 1)
PROWLARR = Service("prowlarr", 9696, 1)
SERVICES = [SONARR, RADARR, LIDARR, PROWLARR]


def request(service, path, trace_id=None, data=None):
    separator = "&" if "?" in path else "?"
    url = (
        f"http://127.0.0.1:{service.port}/api/v{service.api_version}/{path}"
        f"{separator}apikey={API_KEY}"
    )
    args = ["curl", "-fsS", "--max-time", "30"]
    if trace_id:
        args.extend(["-H", f"traceparent: 00-{trace_id}-{PARENT_ID}-01"])
    if data is not None:
        args.extend(["-H", "Content-Type: application/json", "--data-binary", json.dumps(data)])
    args.append(url)
    body = machine.succeed(shlex.join(args))
    return json.loads(body) if body.strip() else None


def attributes(entries):
    return {entry["key"]: next(iter(entry["value"].values())) for entry in entries}


def spans_for_service(trace, service):
    spans = []
    for batch in trace["batches"]:
        resource = attributes(batch["resource"]["attributes"])
        if resource.get("service.name") == service:
            for scope in batch["scopeSpans"]:
                spans.extend(scope["spans"])
    return spans


def wait_for_trace(service, trace_id, upstream_url):
    command = f"curl -fsS -H 'Accept: application/json' http://127.0.0.1:3200/api/traces/{trace_id}"
    deadline = time.monotonic() + 60
    last_result = "No trace received"

    while time.monotonic() < deadline:
        status, body = machine.execute(command)
        if status == 0:
            trace = json.loads(body)
            spans = spans_for_service(trace, service.name)
            servers = [span for span in spans if span["kind"] == "SPAN_KIND_SERVER"]
            clients = [
                span
                for span in spans
                if span["kind"] == "SPAN_KIND_CLIENT"
                and attributes(span["attributes"]).get("url.full", "").startswith(upstream_url)
            ]
            if servers and clients:
                return trace, servers[0], clients[0]
            last_result = body
        time.sleep(1)

    raise AssertionError(last_result)


def check_trace(service, trace_id, upstream_url, expected_status, method="GET"):
    trace, server, client = wait_for_trace(service, trace_id, upstream_url)
    for secret in [API_KEY, INDEXER_API_KEY]:
        assert secret not in json.dumps(trace), trace
    assert base64.b64decode(server["traceId"]).hex() == trace_id, server
    assert base64.b64decode(server["parentSpanId"]).hex() == PARENT_ID, server
    assert client["traceId"] == server["traceId"], (server, client)
    assert client["parentSpanId"] == server["spanId"], (server, client)
    assert attributes(server["attributes"])["http.request.method"] == method, server

    client_attributes = attributes(client["attributes"])
    assert client_attributes["http.request.method"] == "GET", client
    assert int(client_attributes["http.response.status_code"]) == expected_status, client
    assert client_attributes["server.address"] == urlsplit(upstream_url).hostname, client

    upstream_start = int(client["startTimeUnixNano"])
    upstream_end = int(client["endTimeUnixNano"])
    assert upstream_end - upstream_start >= 250_000_000, client
    assert int(server["startTimeUnixNano"]) <= upstream_start, (server, client)
    assert int(server["endTimeUnixNano"]) >= upstream_end, (server, client)
    if expected_status >= 400:
        assert client["status"]["code"] == "STATUS_CODE_ERROR", client
    print(
        f"{service.name} upstream HTTP {expected_status}: "
        f"{(upstream_end - upstream_start) / 1e6:.0f} ms"
    )


def check_indexer():
    resource = next(
        entry
        for entry in request(PROWLARR, "indexer/schema")
        if entry["implementation"] == "Newznab"
    )
    resource.update(
        name="Tracing fixture",
        appProfileId=request(PROWLARR, "appprofile")[0]["id"],
        priority=25,
        redirect=True,
    )
    settings = {
        "baseUrl": "https://indexer.test",
        "apiPath": "/api",
        "apiKey": INDEXER_API_KEY,
    }
    for field in resource["fields"]:
        if field["name"] in settings:
            field["value"] = settings[field["name"]]

    trace_id = "44444444444444444444444444444444"
    request(PROWLARR, "indexer/test", trace_id, resource)
    check_trace(PROWLARR, trace_id, "https://indexer.test/api", 200, method="POST")


machine.start()
machine.wait_for_unit("tempo.service")
machine.wait_for_unit("alloy.service")
machine.wait_for_unit("nginx.service")
machine.wait_for_open_port(18080)
for service in SERVICES:
    machine.wait_for_open_port(service.port, timeout=timedelta(minutes=2))
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:3200/ready")

try:
    with subtest("Sonarr exports a lookup and its upstream wait through Alloy into Tempo"):
        trace_id = "0123456789abcdef0123456789abcdef"
        result = request(SONARR, "series/lookup?term=tvdb:1", trace_id)
        assert result[0]["tvdbId"] == 1, result
        check_trace(SONARR, trace_id, "https://skyhook.sonarr.tv/v2/tvdb/shows/eng/1/official", 200)

    with subtest("failed metadata calls retain HTTP errors in the same trace"):
        trace_id = "abcdef0123456789abcdef0123456789"
        assert request(SONARR, "series/lookup?term=tvdb:2", trace_id) == []
        check_trace(SONARR, trace_id, "https://skyhook.sonarr.tv/v2/tvdb/shows/eng/2/official", 404)

    with subtest("Radarr exports a movie lookup and metadata call"):
        trace_id = "22222222222222222222222222222222"
        result = request(RADARR, "movie/lookup?term=tmdb:1", trace_id)
        assert result[0]["tmdbId"] == 1, result
        check_trace(RADARR, trace_id, "https://api.radarr.video/v1/movie/1", 200)

    with subtest("Prowlarr traces a real Newznab connection test and redacts its API key"):
        check_indexer()

    with subtest("Lidarr exports artist metadata tracing on .NET 8"):
        trace_id = "33333333333333333333333333333333"
        artist_id = "11111111-1111-4111-8111-111111111111"
        result = request(LIDARR, f"artist/lookup?term=mbid:{artist_id}", trace_id)
        assert result[0]["foreignArtistId"] == artist_id, result
        check_trace(LIDARR, trace_id, f"https://api.lidarr.audio/api/v0.4/artist/{artist_id}", 200)

except Exception:
    print(
        machine.succeed(
            "journalctl -u sonarr -u radarr -u lidarr -u prowlarr "
            "-u alloy -u tempo -n 200 --no-pager"
        )
    )
    raise
