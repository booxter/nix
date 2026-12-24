"""Exercise Radarr's import history, upgrade decisions and release parsing."""

import argparse
import base64
import json
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from torznab import BASE_URL, OTHER_TORRENT, TITLE, TORRENT, Indexer, info_hash

DOWNLOAD_ID = info_hash(TORRENT)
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
                        "labels": ["radarr"],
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
    initial = wait_for(lambda: queue(api), "the grabbed download to appear in the queue")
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
    recovered = wait_for(lambda: queue(api), "the restarted download client to populate the queue")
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


def configure_upgrades(api, movie):
    # The same BluRay now appears in search results as a higher-quality remux.
    profile = api.request(f"qualityprofile/{movie['qualityProfileId']}")
    profile.update(upgradeAllowed=True, cutoff=31)
    api.request(f"qualityprofile/{profile['id']}", profile, method="PUT")

    schema = next(
        row for row in api.request("indexer/schema") if row["implementation"] == "Torznab"
    )
    schema.update(name="Fixture", enableAutomaticSearch=True, enableInteractiveSearch=True)
    for field in schema["fields"]:
        if field["name"] == "baseUrl":
            field["value"] = BASE_URL
        if field["name"] == "categories":
            field["value"] = [2000]
    api.request("indexer", schema)


def check_upgrades(client, indexer):
    api = Api()
    (movie,) = api.request("movie")
    movie_id = movie["id"]
    assert movie["hasFile"], movie
    configure_upgrades(api, movie)

    api.command("MoviesSearch", movieIds=[movie_id])
    assert indexer.downloads > 0, "Radarr never fetched the candidate torrent"
    assert not client.added, "Radarr sent the current torrent to Transmission again"
    history = api.request("history?downloadId=" + DOWNLOAD_ID)["records"]
    assert sum(event["eventType"] == "grabbed" for event in history) == 1, history

    # The same title and URL can legitimately point to a new torrent.
    indexer.torrent = OTHER_TORRENT
    api.command("MoviesSearch", movieIds=[movie_id])
    assert client.added == [info_hash(OTHER_TORRENT)], client.added

    indexer.torrent = TORRENT
    (release,) = api.request(f"release?movieId={movie_id}")
    assert release["title"] == TITLE, release
    api.request("release", release)
    assert client.added == [info_hash(OTHER_TORRENT), DOWNLOAD_ID], client.added


def port_open():
    try:
        with socket.create_connection(("127.0.0.1", 7878), timeout=1):
            return True
    except OSError:
        return False


def parse_movie(api, title):
    result = api.request("parse?" + urlencode({"title": title}))
    parsed = result.get("parsedMovieInfo")
    assert parsed is not None, f"Radarr could not parse {title!r}: {result}"
    return parsed


def check_parser():
    api = Api()
    for title in [
        "Taxi.1998.BDRemux.mkv",
        "Taxi 1998.mkv",
        "Taxi (1998).mkv",
        "Taxi [1998].mkv",
    ]:
        parsed = parse_movie(api, title)
        assert parsed["movieTitles"] == ["Taxi"] and parsed["year"] == 1998, parsed

    anime = parse_movie(api, "[Group] Taxi (1998) [1080p] [12345678].mkv")
    assert anime["movieTitles"] == ["Taxi"] and anime["releaseGroup"] == "Group", anime

    unknown = "[Group 1998] Movie Without A Year.mkv"
    result = api.request("parse?" + urlencode({"title": unknown}))
    assert result.get("parsedMovieInfo") is None, result

    for title, plain_title, movie_title, year in [
        (
            "[Taxi 1998] [BDRemux Rutracker.org].mkv",
            "Taxi 1998 [BDRemux Rutracker.org].mkv",
            "Taxi",
            1998,
        ),
        ("[Taxi 1998] [BDRemux Rutracker.org]", "Taxi 1998 [BDRemux Rutracker.org]", "Taxi", 1998),
        ("[Taxi 1998].mkv", "Taxi 1998.mkv", "Taxi", 1998),
        ("[Taxi.1998].mkv", "Taxi.1998.mkv", "Taxi", 1998),
        (
            "[2001 A Space Odyssey 1968].mkv",
            "2001 A Space Odyssey 1968.mkv",
            "2001 A Space Odyssey",
            1968,
        ),
    ]:
        plain = parse_movie(api, plain_title)
        parsed = parse_movie(api, title)
        assert parsed["movieTitles"] == [movie_title] and parsed["year"] == year, parsed
        for field in ["quality", "languages", "releaseGroup", "edition"]:
            assert parsed.get(field) == plain.get(field), (title, field, parsed, plain)
        assert parsed["originalTitle"] == title, parsed
        assert parsed["releaseTitle"] == title.removesuffix(".mkv"), parsed

    print(
        "Parsed bracketed titles while preserving quality, release identity, and subgroup parsing"
    )


def check_languages():
    api = Api()
    for tags, expected in [
        ("[eng] + sub [rus, eng]", {"English"}),
        ("[fre] + sub[rus, eng]", {"French"}),
        ("[eng]+[fre]+[ger] + sub[rus, eng]", {"English", "French", "German"}),
        ("[rus]+[ger]+sub(eng)", {"Russian", "German"}),
        ("[eng] + [rus] + SUB (eng)", {"English", "Russian"}),
        ("[eng]+[rus]", {"English", "Russian"}),
    ]:
        title = f"Taxi 1998 BDRemux 1080p {tags}"
        parsed = parse_movie(api, title)
        assert {language["name"] for language in parsed["languages"]} == expected, parsed
        assert parsed["releaseTitle"] == title, parsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["history", "parser", "languages", "upgrades"])
    args = parser.parse_args()
    if args.case == "languages":
        check_languages()
        return

    if args.case == "parser":
        check_parser()
        return

    if args.case == "history":
        create_source()

    client = Transmission()
    with client.server() as server, Indexer() as indexer:
        threads = [threading.Thread(target=s.serve_forever) for s in (server, indexer)]
        for thread in threads:
            thread.start()
        try:
            if args.case == "history":
                check_history(client)
            else:
                check_upgrades(client, indexer)
        finally:
            server.shutdown()
            indexer.shutdown()
            for thread in threads:
                thread.join()


def create_source():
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


if __name__ == "__main__":
    main()
