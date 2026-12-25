"""API client and controlled Transmission responses for download identity tests."""

import base64
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from torznab import TORRENT, info_hash

DOWNLOAD_ID = info_hash(TORRENT)
SOURCE = Path("/srv/downloads/opaque-download.mkv")


class Api:
    def __init__(self, url, key):
        self.url = url
        self.key = key

    def request(self, path, payload=None, *, method=None):
        request = Request(
            self.url + path,
            data=None if payload is None else json.dumps(payload).encode(),
            method=method,
            headers={
                "X-Api-Key": self.key,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            raise AssertionError(f"{path}: {error.code}: {error.read().decode()}") from error

    def command(self, name, **fields):
        command = self.request("command", {"name": name, **fields})
        result = wait_for(
            lambda: self.finished_command(command["id"]),
            f"{name} to finish",
        )
        assert result["status"] == "completed", result

    def finished_command(self, command_id):
        command = self.request(f"command/{command_id}")
        if command["status"] in {"completed", "failed", "aborted"}:
            return command
        return None


def wait_for(predicate, description, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {description}")


class Transmission:
    """A download client whose completion we control independently of its files."""

    def __init__(self, category):
        self.category = category
        self.added = []
        self.complete = False

    def reply(self, method, arguments):
        if method == "session-get":
            return {"version": "4.0.6", "rpc-version": 17, "download-dir": "/srv/downloads"}
        if method == "torrent-get":
            torrents = []
            if DOWNLOAD_ID in self.added:
                torrents.append(
                    {
                        "id": 1,
                        "hashString": DOWNLOAD_ID.lower(),
                        "name": SOURCE.name,
                        "downloadDir": str(SOURCE.parent),
                        "totalSize": SOURCE.stat().st_size,
                        "leftUntilDone": 0 if self.complete else 1,
                        "status": 6 if self.complete else 4,
                        "labels": [self.category],
                        "seedRatioMode": 2,
                        "seedIdleMode": 2,
                    }
                )
            return {"torrents": torrents}
        if method == "torrent-add":
            if "metainfo" in arguments:
                download_id = info_hash(base64.b64decode(arguments["metainfo"]))
            else:
                download_id = arguments["filename"].split("btih:")[1]
            self.added.append(download_id)
            return {"torrent-added": {"id": len(self.added), "hashString": download_id.lower()}}
        if method in {"torrent-set", "queue-move-top"}:
            return {}
        raise AssertionError(f"Unexpected Transmission request: {method}")

    def server(self):
        client = self

        class Handler(BaseHTTPRequestHandler):
            def end_headers(self):
                # This server closes every connection; keep clients from pooling it.
                self.send_header("Connection", "close")
                super().end_headers()

            def do_GET(self):
                self.send_response(409)
                self.send_header("X-Transmission-Session-Id", "test-session")
                self.end_headers()

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.log_message("RPC request: %s", request)
                reply = client.reply(request["method"], request.get("arguments"))
                body = json.dumps({"result": "success", "arguments": reply}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                self.log_message("RPC response: %s", body.decode())

            def log_message(self, message, *args):
                print(f"Transmission {self.client_address}: {message % args}", flush=True)

        return ThreadingHTTPServer(("127.0.0.1", 9091), Handler)
