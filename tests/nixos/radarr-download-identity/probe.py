"""Keep a download associated with its movie after an unparseable manual import."""

import json
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

DOWNLOAD_ID = "0123456789ABCDEF0123456789ABCDEF01234567"
SOURCE = Path("/srv/downloads/opaque-download.mkv")


class Api:
    def request(self, path, payload=None, *, method=None):
        request = Request(
            "http://127.0.0.1:7878/api/v3/" + path,
            data=None if payload is None else json.dumps(payload).encode(),
            method=method,
            headers={
                "X-Api-Key": "radarr-identity-test-key",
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

    def __init__(self):
        self.added = False
        self.complete = False

    def reply(self, method):
        if method == "session-get":
            return {"version": "4.0.6", "rpc-version": 17, "download-dir": "/srv/downloads"}
        if method == "torrent-get":
            torrents = []
            if self.added:
                torrents.append(
                    {
                        "id": 1,
                        "hashString": DOWNLOAD_ID.lower(),
                        "name": SOURCE.name,
                        "downloadDir": str(SOURCE.parent),
                        "totalSize": SOURCE.stat().st_size,
                        "leftUntilDone": 0 if self.complete else 1,
                        "status": 6 if self.complete else 4,
                        "labels": ["radarr"],
                        "seedRatioMode": 2,
                        "seedIdleMode": 2,
                    }
                )
            return {"torrents": torrents}
        if method == "torrent-add":
            self.added = True
            return {"torrent-added": {"id": 1, "hashString": DOWNLOAD_ID.lower()}}
        if method in {"torrent-set", "queue-move-top"}:
            return {}
        raise AssertionError(f"Unexpected Transmission request: {method}")

    def server(self):
        client = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(409)
                self.send_header("X-Transmission-Session-Id", "test-session")
                self.end_headers()

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body = json.dumps(
                    {"result": "success", "arguments": client.reply(request["method"])}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format, *_args):
                pass

        return ThreadingHTTPServer(("127.0.0.1", 9091), Handler)


def add_movie(api):
    api.request("rootfolder", {"path": "/srv/movies"})
    profile = api.request("qualityprofile")[0]
    movie = api.request(
        "movie",
        {
            "title": "Reflink Movie",
            "tmdbId": 1,
            "qualityProfileId": profile["id"],
            "rootFolderPath": "/srv/movies",
            "monitored": True,
            "minimumAvailability": "released",
            "addOptions": {"searchForMovie": False},
        },
    )
    api.command("RefreshMovie", movieIds=[movie["id"]])
    return movie["id"]


def grab_movie(api):
    client = next(
        schema
        for schema in api.request("downloadclient/schema")
        if schema["implementation"] == "Transmission"
    )
    values = {"host": "127.0.0.1", "port": 9091, "movieCategory": "radarr"}
    for field in client["fields"]:
        if field["name"] in values:
            field["value"] = values[field["name"]]
    client.update(name="Test Transmission", enable=True, removeCompletedDownloads=False)
    api.request("downloadclient", client)
    releases = api.request(
        "release/push",
        {
            "title": "Reflink.Movie.2020.1080p.BluRay.x264-TEST",
            "magnetUrl": f"magnet:?xt=urn:btih:{DOWNLOAD_ID}",
            "protocol": "torrent",
            "publishDate": "2026-01-01T00:00:00Z",
            "size": 100_000_000,
            "seeders": 10,
        },
    )
    assert releases[0]["approved"], releases
    wait_for(lambda: api.request("history?downloadId=" + DOWNLOAD_ID)["records"], "grab history")


def queue(api):
    return api.request("queue?includeUnknownMovieItems=true")["records"]


def check_history(client):
    api = Api()
    movie_id = add_movie(api)
    grab_movie(api)
    print("Recorded the grab through Radarr's release API", flush=True)
    api.command("RefreshMonitoredDownloads")
    initial = queue(api)
    assert len(initial) == 1 and initial[0].get("movieId") == movie_id, initial

    # Import without a download ID, as with Wanted -> Manual Import. Radarr
    # associates the file with the sole outstanding grab through its history.
    api.command(
        "ManualImport",
        importMode="copy",
        files=[
            {
                "path": str(SOURCE),
                "movieId": movie_id,
                "quality": {"quality": {"id": 7}, "revision": {"version": 1}},
                "languages": [{"id": 1, "name": "English"}],
            }
        ],
    )
    assert api.request(f"movie/{movie_id}")["hasFile"]
    history = api.request("history?downloadId=" + DOWNLOAD_ID)["records"]
    assert [event["eventType"] for event in history] == ["downloadFolderImported", "grabbed"], (
        history
    )
    assert history[0]["sourceTitle"] == SOURCE.stem, history
    print("Recorded the opaque import against the original grab", flush=True)

    # Exercise reconstruction from persisted state, rather than the cached match.
    subprocess.run(["systemctl", "restart", "radarr"], check=True)
    wait_for(port_open, "Radarr to restart")
    api.command("RefreshMonitoredDownloads")
    recovered = queue(api)
    assert len(recovered) == 1 and recovered[0].get("movieId") == movie_id, (
        "Lost movie identity after the unparseable import replaced the grab as latest history",
        recovered,
    )

    client.complete = True
    api.command("RefreshMonitoredDownloads")
    wait_for(lambda: not queue(api), "the previously imported download to leave the queue")
    assert api.request(f"movie/{movie_id}")["hasFile"]
    assert SOURCE.exists(), "Completing tracking removed the seeding source"
    history = api.request("history?downloadId=" + DOWNLOAD_ID)["records"]
    assert sum(event["eventType"] == "downloadFolderImported" for event in history) == 1, history
    print("Recovered the movie after restart and completed tracking without another import")


def port_open():
    try:
        with socket.create_connection(("127.0.0.1", 7878), timeout=1):
            return True
    except OSError:
        return False


def main():
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=64x48:rate=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "60",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(SOURCE),
        ],
        check=True,
    )
    client = Transmission()
    with client.server() as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            check_history(client)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
