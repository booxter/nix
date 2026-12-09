# ruff: noqa: F821
# The NixOS test driver provides machine and subtest.

import base64
import json
import shlex
import time

API_KEY = "arr-otel-api-key"
PARENT_ID = "0123456789abcdef"


def request(path, trace_id):
    url = f"http://127.0.0.1:8989/api/v3/{path}&apikey={API_KEY}"
    parent = f"00-{trace_id}-{PARENT_ID}-01"
    return json.loads(
        machine.succeed(f"curl -fsS -H {shlex.quote('traceparent: ' + parent)} {shlex.quote(url)}")
    )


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


def wait_for_trace(trace_id, upstream_path):
    command = f"curl -fsS -H 'Accept: application/json' http://127.0.0.1:3200/api/traces/{trace_id}"
    deadline = time.monotonic() + 60
    last_result = "No trace received"

    while time.monotonic() < deadline:
        status, body = machine.execute(command)
        if status == 0:
            trace = json.loads(body)
            spans = spans_for_service(trace, "sonarr")
            servers = [span for span in spans if span["kind"] == "SPAN_KIND_SERVER"]
            clients = [
                span
                for span in spans
                if span["kind"] == "SPAN_KIND_CLIENT"
                and upstream_path in attributes(span["attributes"]).get("url.full", "")
            ]
            if servers and clients:
                return trace, servers[0], clients[0]
            last_result = body
        time.sleep(1)

    raise AssertionError(last_result)


def check_trace(trace_id, upstream_path, expected_status):
    trace, server, client = wait_for_trace(trace_id, upstream_path)
    assert API_KEY not in json.dumps(trace), trace
    assert base64.b64decode(server["traceId"]).hex() == trace_id, server
    assert base64.b64decode(server["parentSpanId"]).hex() == PARENT_ID, server
    assert client["traceId"] == server["traceId"], (server, client)
    assert client["parentSpanId"] == server["spanId"], (server, client)

    client_attributes = attributes(client["attributes"])
    assert client_attributes["http.request.method"] == "GET", client
    assert int(client_attributes["http.response.status_code"]) == expected_status, client
    assert client_attributes["server.address"] == "skyhook.sonarr.tv", client

    upstream_start = int(client["startTimeUnixNano"])
    upstream_end = int(client["endTimeUnixNano"])
    assert upstream_end - upstream_start >= 250_000_000, client
    assert int(server["startTimeUnixNano"]) <= upstream_start, (server, client)
    assert int(server["endTimeUnixNano"]) >= upstream_end, (server, client)
    if expected_status >= 400:
        assert client["status"]["code"] == "STATUS_CODE_ERROR", client
    print(f"Sonarr upstream HTTP {expected_status}: {(upstream_end - upstream_start) / 1e6:.0f} ms")


machine.start()
machine.wait_for_unit("tempo.service")
machine.wait_for_unit("alloy.service")
machine.wait_for_unit("nginx.service")
machine.wait_for_open_port(18080)
machine.wait_for_open_port(8989, timeout=60)
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:3200/ready")

try:
    with subtest("Sonarr exports a lookup and its upstream wait through Alloy into Tempo"):
        trace_id = "0123456789abcdef0123456789abcdef"
        result = request("series/lookup?term=tvdb:1", trace_id)
        assert result[0]["tvdbId"] == 1, result
        check_trace(trace_id, "/v2/tvdb/shows/eng/1/official", 200)

    with subtest("failed metadata calls retain HTTP errors in the same trace"):
        trace_id = "abcdef0123456789abcdef0123456789"
        assert request("series/lookup?term=tvdb:2", trace_id) == []
        check_trace(trace_id, "/v2/tvdb/shows/eng/2/official", 404)
except Exception:
    print(machine.succeed("journalctl -u sonarr -u alloy -u tempo -n 200 --no-pager"))
    raise
