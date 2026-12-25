"""One album is waiting for import. Its two tracks appear in history separately."""

import json
import os
import shutil
import sys
import tarfile
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DOWNLOAD = Path(sys.argv[1])
SINGLE_TRACK = bool(os.environ.get("SINGLE_TRACK"))
MULTI_DISC = bool(os.environ.get("MULTI_DISC"))
ARCHIVED = bool(os.environ.get("ARCHIVED_DOWNLOAD"))
if ARCHIVED:
    (DOWNLOAD / "Album.cue").write_text(
        'PERFORMER "Example Artist"\n'
        'FILE "01.oga" WAVE\n  TRACK 01 AUDIO\n    TITLE "First track"\n    INDEX 01 00:00:00\n'
        'FILE "02.wav" WAVE\n  TRACK 02 AUDIO\n    TITLE "Alternate title"\n'
        '    PERFORMER "Guest Artist"\n    INDEX 01 00:00:00\n'
    )
    with tarfile.open(DOWNLOAD / "release.tar.gz", "w:gz") as archive:
        for name in ("01.oga", "02.flac", "Album.cue"):
            path = DOWNLOAD / name
            archive.add(path, arcname=path.name)
            path.unlink()
DOWNLOAD_SIZE = (
    DOWNLOAD.stat().st_size
    if DOWNLOAD.is_file()
    else sum(path.stat().st_size for path in DOWNLOAD.rglob("*") if path.is_file())
)
ARTIST = {"id": 7, "artistName": "Example Artist"}
UPGRADE = bool(os.environ.get("UPGRADE"))
if UPGRADE:
    ARTIST["qualityProfileId"] = 2
QUALITIES = [
    {"id": 2, "name": "MP3-320"},
    {"id": 1, "name": "FLAC"},
    {"id": 3, "name": "FLAC 24bit"},
]
RELEASE = {
    "id": 81,
    "albumId": 3,
    "title": "Example Album",
    "foreignReleaseId": "example-release",
    "trackCount": 1 if SINGLE_TRACK else 2,
    "mediumCount": 1,
    "format": "CD",
    "monitored": True,
}
ALBUM = {
    "id": 3,
    "title": "Example Album",
    "artistId": ARTIST["id"],
    "artist": ARTIST,
    "releases": [RELEASE],
    "monitored": True,
}
QUEUE_ENTRY = {
    "id": 42,
    "artistId": ARTIST["id"],
    "albumId": ALBUM["id"],
    "title": ALBUM["title"],
    "downloadId": "SABnzbd_nzo_album",
    "downloadClient": "SABnzbd",
    "protocol": "UsenetDownloadProtocol",
    "status": "completed",
    "trackedDownloadStatus": "warning",
    "trackedDownloadState": os.environ.get("TRACKED_DOWNLOAD_STATE", "importFailed"),
    "outputPath": str(DOWNLOAD),
}
UNFINISHED = {
    "id": 43,
    "title": "Unfinished album download",
    "downloadId": "SABnzbd_nzo_unfinished_album",
    "protocol": "UsenetDownloadProtocol",
    "downloadClient": "SABnzbd",
    "status": "downloading",
    "size": 200,
    "sizeleft": 100,
}
TRACKS = [
    {
        "id": track_id,
        "albumId": ALBUM["id"],
        "artistId": ARTIST["id"],
        "title": title,
        "trackNumber": str(number),
        "absoluteTrackNumber": number,
        "mediumNumber": 1,
        "duration": 1000,
    }
    for number, track_id, title in [(1, 12, "First track"), (2, 11, "Second track")]
    if number <= RELEASE["trackCount"]
]
TRACKS_BY_RELEASE = {81: TRACKS}
if MULTI_DISC:
    RELEASE.update(trackCount=4, mediumCount=2)
    TRACKS.extend(
        {
            **track,
            "id": track["id"] + 20,
            "mediumNumber": 2,
            "absoluteTrackNumber": track["absoluteTrackNumber"] + 2,
        }
        for track in TRACKS[:2]
    )
if os.environ.get("OFFER_REISSUE"):
    ALBUM["releases"].append(
        {
            **RELEASE,
            "id": 82,
            "title": "Example Album Reissue",
            "foreignReleaseId": "example-reissue",
            "monitored": False,
        }
    )
    # Both editions contain the same songs in the same order, with distinct
    # Lidarr track IDs. The operator's edition choice determines those IDs.
    TRACKS_BY_RELEASE[82] = [{**track, "id": track["id"] + 10} for track in TRACKS]
COMMAND = {"id": 1, "name": "ManualImport", "status": "completed"}
PUBLISH_SECOND = Path("/run/lidarr-fixture/publish-second-track")


def page(records):
    return {"page": 1, "pageSize": 250, "totalRecords": len(records), "records": records}


def download_history(query):
    slots = []
    if (
        query.get("nzo_ids") == [QUEUE_ENTRY["downloadId"]]
        and not Path("/run/lidarr-fixture/download-expired").exists()
    ):
        downloading = Path("/run/lidarr-fixture/downloading").exists()
        slots.append(
            {
                "nzo_id": QUEUE_ENTRY["downloadId"],
                "name": DOWNLOAD.name,
                "status": "Downloading" if downloading else "Completed",
                "storage": str(DOWNLOAD),
                "loaded": False,
                "time_added": 1788549636,
                "completed": 1788552041,
                "bytes": DOWNLOAD_SIZE,
                "category": "music",
            }
        )
    return {"history": {"slots": slots}}


class AlbumImport:
    def __init__(self):
        self.commands = []
        self.imported_at = None

    def queue(self):
        if self.commands or Path("/run/lidarr-fixture/queue-hidden").exists():
            return page([UNFINISHED])
        if Path("/run/lidarr-fixture/downloading").exists():
            return page([{**QUEUE_ENTRY, "status": "downloading"}, UNFINISHED])
        entries = [QUEUE_ENTRY, UNFINISHED]
        if Path("/run/lidarr-fixture/shared-download").exists():
            entries.extend(
                {
                    **QUEUE_ENTRY,
                    "id": row,
                    "title": f"Earlier recording {row}",
                    "outputPath": str(DOWNLOAD.parent / "Missing"),
                }
                for row in (45, 46, 47)
            )
        if os.environ.get("OFFER_REISSUE"):
            # Keep a technical stop alongside the operator's edition choice.
            entries.append(
                {
                    **QUEUE_ENTRY,
                    "id": 44,
                    "downloadId": "SABnzbd_nzo_missing",
                    "title": "Missing download",
                    "outputPath": str(DOWNLOAD.parent / "Missing"),
                }
            )
        return page(entries)

    def library_tracks(self, release_id):
        tracks = TRACKS_BY_RELEASE[release_id]
        if not UPGRADE and not Path("/run/lidarr-fixture/library-complete").exists():
            return tracks
        return [
            {
                **track,
                "hasFile": True,
                "trackFileId": 112 if self.commands and track["id"] == 12 else track["id"],
            }
            for track in tracks
        ]

    def manual_imports(self, folder):
        workspace = Path(folder)
        files = []
        for track in TRACKS:
            name = (
                "Complete performance.flac"
                if SINGLE_TRACK
                else f"{track['absoluteTrackNumber']:02}.flac"
            )
            if MULTI_DISC:
                name = f"disc {track['mediumNumber']}/{int(track['trackNumber']):02}.flac"
            if ARCHIVED and name == "01.flac":
                name = "01.oga"
            (path,) = workspace.rglob(name)
            files.append(
                {
                    "path": str(path),
                    "name": path.name,
                    "size": path.stat().st_size,
                    "artist": ARTIST,
                    "album": {"id": ALBUM["id"]},
                    "albumReleaseId": RELEASE["id"],
                    "tracks": [track],
                    "rejections": [{"type": "permanent", "reason": "Has missing tracks"}]
                    if UPGRADE
                    else [],
                    "quality": {"quality": {"id": 1, "name": "FLAC"}},
                }
            )
        return files

    def submit(self, command):
        # Reading each submitted path exercises Lidarr's access to the staged tracks.
        library = Path("/run/lidarr-fixture/library")
        library.mkdir(exist_ok=True)
        for entry in command["files"]:
            source = Path(entry["path"])
            target = (
                library / source.parent.name / source.name if MULTI_DISC else library / source.name
            )
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)
        self.commands.append(command)
        self.imported_at = datetime.now(UTC).isoformat(timespec="seconds")

    def history(self):
        if not self.commands:
            return page([])
        Path("/run/lidarr-fixture/history-checked").touch()
        release_id = self.commands[-1]["files"][0]["albumReleaseId"]
        submitted_paths = {
            track_id: item["path"]
            for item in self.commands[-1]["files"]
            for track_id in item["trackIds"]
        }
        tracks = TRACKS_BY_RELEASE[release_id]
        visible = tracks if PUBLISH_SECOND.exists() else tracks[:1]
        records = []
        for track in visible:
            if track["id"] not in submitted_paths:
                continue
            number = track["absoluteTrackNumber"]
            name = Path(submitted_paths[track["id"]]).name
            if MULTI_DISC:
                name = f"disc {track['mediumNumber']}/{name}"
            records.append(
                {
                    "id": 90 + number,
                    "eventType": "trackFileImported",
                    "date": self.imported_at,
                    "albumId": ALBUM["id"],
                    "artistId": ARTIST["id"],
                    "trackId": track["id"],
                    "data": {
                        "fileId": str(100 + track["id"]),
                        "droppedPath": submitted_paths[track["id"]],
                        "importedPath": f"/music/Example Album/{name}",
                    },
                }
            )
        return page(records)


album = AlbumImport()


class Lidarr(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        match url.path:
            case "/api":
                payload = download_history(query)
            case "/api/v3/queue":
                payload = page([])  # Radarr has no jobs in this fixture.
            case "/api/v1/queue" if Path("/run/lidarr-fixture/queue-unavailable").exists():
                self.send_error(503)
                return
            case "/api/v1/queue":
                payload = album.queue()
            case "/api/v1/album/3":
                payload = ALBUM
            case "/api/v1/qualityprofile/2":
                payload = {
                    "id": 2,
                    "upgradeAllowed": True,
                    "items": [{"quality": quality, "allowed": True} for quality in QUALITIES],
                }
            case "/api/v1/trackfile":
                payload = [
                    {
                        "id": track_id,
                        "albumId": 3,
                        "dateAdded": "2026-09-01T12:00:00Z",
                        "quality": {"quality": quality},
                    }
                    for track_id, quality in [(12, QUALITIES[0]), (11, QUALITIES[2])]
                ]
            case "/api/v1/track" if "albumReleaseId" in query:
                payload = album.library_tracks(int(query["albumReleaseId"][0]))
            case "/api/v1/manualimport" if query.get("artistId") == ["7"]:
                payload = album.manual_imports(query["folder"][0])
            case "/api/v1/blocklist":
                entry = {
                    "artistId": ARTIST["id"],
                    "albumIds": [ALBUM["id"]],
                    "sourceTitle": "Example Artist - Example Album [CD]",
                    "indexer": "fixture",
                    "date": "2026-11-03T12:00:00Z",
                }
                payload = page([entry] if Path("/run/lidarr-fixture/blocked").exists() else [])
            case "/api/v1/history" if query.get("eventType") == ["1"]:
                payload = page(
                    [
                        {
                            "id": 89,
                            "eventType": "grabbed",
                            "data": {"releaseSource": "Search", "indexer": "fixture"},
                            "date": "2026-09-22T12:00:00Z",
                            "albumId": ALBUM["id"],
                            "artistId": ARTIST["id"],
                            "downloadId": QUEUE_ENTRY["downloadId"],
                            "sourceTitle": "Example Artist - Example Album [CD]",
                            "quality": {"quality": {"name": "FLAC"}},
                        }
                    ]
                )
            case "/api/v1/history" if query.get("albumId") == ["3"]:
                payload = album.history()
            case "/api/v1/command/1":
                Path("/run/lidarr-fixture/command-checked").touch()
                payload = COMMAND
            case "/fixture/imports":
                payload = album.commands
            case _:
                self.send_error(404)
                return
        self.send_json(payload)

    def do_POST(self):
        if self.path != "/api/v1/command":
            self.send_error(404)
            return
        album.submit(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if Path("/run/lidarr-fixture/drop-reply").exists():
            # The files reached the library, but Repairr never receives the command ID.
            self.close_connection = True
            return
        self.send_json(COMMAND)

    def send_json(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


HTTPServer(("127.0.0.1", int(sys.argv[2])), Lidarr).serve_forever()
