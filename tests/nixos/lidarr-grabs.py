"""Search and grab same-titled recordings through Lidarr's public API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from downloads import DOWNLOAD_ID, SOURCE, Api, Transmission, wait_for
from torznab import BASE_URL, Indexer

api = Api("http://127.0.0.1:8686/api/v1/", "lidarr-grabs-test-key")
title = "Reflink Artist & Another Composer: Violin Concertos - Soloist, Symphony Orchestra"
artist = json.loads(Path("/etc/lidarr-artist.json").read_text())


def metadata():
    template = artist["albums"][0]
    artist["albums"] = []
    records = {f"/api/v0.4/artist/{artist['id']}": artist}
    for year in (1996, 2018):
        album = json.loads(Path("/etc/lidarr-album.json").read_text())
        release = album["releases"][0]
        track = release["tracks"][0]
        for entry in (album, release, track):
            entry["id"] = entry["id"][:-4] + str(year)
        track["recordingId"] = track["recordingId"][:-4] + str(year)
        for entry in (album, release):
            entry.update(title="Violin Concertos", releaseDate=f"{year}-01-01T00:00:00Z")
        artist["albums"].append({key: album[key] for key in template})
        records[f"/api/v0.4/album/{album['id']}"] = album
    return records


class MetadataHandler(BaseHTTPRequestHandler):
    records = metadata()

    def do_GET(self):
        if self.path not in self.records:
            self.send_error(404)
            return
        body = json.dumps(self.records[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def configure(endpoint, implementation, fields, **options):
    schema = next(
        row for row in api.request(endpoint + "/schema") if row["implementation"] == implementation
    )
    for field in schema["fields"]:
        if field["name"] in fields:
            field["value"] = fields[field["name"]]
    api.request(endpoint, dict(schema, name=implementation, **options))


def setup():
    quality = api.request("qualityprofile")[0]["id"]
    profile = api.request("metadataprofile")[0]["id"]
    api.request(
        "rootfolder",
        {
            "name": "Music",
            "path": "/srv/music",
            "defaultQualityProfileId": quality,
            "defaultMetadataProfileId": profile,
        },
    )
    added = api.request(
        "artist",
        {
            "artistName": artist["artistName"],
            "foreignArtistId": artist["id"],
            "qualityProfileId": quality,
            "metadataProfileId": profile,
            "rootFolderPath": "/srv/music",
            "monitored": True,
            "addOptions": {"searchForMissingAlbums": False},
        },
    )

    def albums():
        rows = api.request(f"album?artistId={added['id']}")
        if len(rows) == 2 and all(row.get("releases") for row in rows):
            return {int(row["releaseDate"][:4]): row["id"] for row in rows}
        return None

    ids = wait_for(albums, "two recordings")
    configure(
        "downloadclient",
        "Transmission",
        {"host": "127.0.0.1", "port": 9091, "musicCategory": "lidarr"},
        enable=True,
    )
    configure(
        "indexer",
        "Torznab",
        {"baseUrl": BASE_URL, "categories": [3000]},
        enableAutomaticSearch=True,
        enableInteractiveSearch=True,
    )
    return ids


def check(indexer):
    ids = setup()

    def search(year, release_title):
        indexer.title = release_title
        (release,) = api.request(f"release?albumId={ids[year]}")
        assert release["title"] == release_title, release
        return release

    wrong = search(2018, title + " (2007) [FLAC|Lossless]")
    assert wrong["rejected"], wrong
    matching = search(2018, title + " (2018) [FLAC|Lossless]")
    assert matching["approved"], matching

    def grab(year, release_title, expected):
        release = search(year, release_title)
        api.request("release", {**release, "albumId": ids[year]})
        api.command("RefreshMonitoredDownloads")
        rows = api.request("queue?includeUnknownArtistItems=true")["records"]
        assert sorted(
            row["albumId"] for row in rows if row.get("downloadId") == DOWNLOAD_ID
        ) == sorted(expected), rows

    # An opaque download name forces queue reconstruction from grab history.
    undated = title + " [FLAC|Lossless]"
    grab(1996, undated, [ids[1996]])
    grab(2018, undated, [ids[2018]])
    grab(2018, "Reflink Artist - Discography 1990-2020 FLAC", ids.values())


SOURCE.write_bytes(b"x")
with (
    ThreadingHTTPServer(("127.0.0.1", 18080), MetadataHandler) as metadata_server,
    Transmission("lidarr").server() as client,
    Indexer(title, "3000") as indexer,
):
    for server in (metadata_server, client, indexer):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    check(indexer)
