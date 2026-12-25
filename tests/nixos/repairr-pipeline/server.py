"""Only the completed download has a SABnzbd history record."""

import json
import os
import sys
import tarfile
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

VIDEO = Path(sys.argv[1])
# Radarr and SABnzbd retain their download metadata if the source disappears.
VIDEO_SIZES = {path: path.stat().st_size for path in sorted(VIDEO.parent.glob("*.mkv"))}
DOWNLOAD_SIZE = sum(VIDEO_SIZES.values())
ARCHIVED_DOWNLOAD = os.environ.get("ARCHIVED_DOWNLOAD") == "1"
if ARCHIVED_DOWNLOAD:
    archive = VIDEO.parent / "release.tar"
    with tarfile.open(archive, "w") as output:
        output.add(VIDEO, arcname=VIDEO.name)
    VIDEO.unlink()
    DOWNLOAD_SIZE = archive.stat().st_size
FIXTURE = Path("/run/radarr-fixture")
COMPLETED_ID = "SABnzbd_nzo_complete"
UNFINISHED_ID = "SABnzbd_nzo_incomplete"
MOVIE = {"id": 42, "tmdbId": 123456, "title": "Example Movie", "year": 2026}
UPGRADE = bool(os.environ.get("UPGRADE"))
QUALITY = {
    "quality": {"id": 1, "name": "HDTV-720p", "resolution": 720},
    "revision": {"version": 1},
}


@dataclass(frozen=True)
class SubmittedImport:
    request: dict
    occurred_at: str


IMPORTS: list[SubmittedImport] = []
REMOVALS: list[dict] = []
QUEUED = {"id": 1, "name": "ManualImport", "status": "queued"}


def page(*records: dict[str, object]) -> dict[str, object]:
    return {"page": 1, "pageSize": 250, "totalRecords": len(records), "records": records}


def radarr_queue() -> dict[str, object]:
    usenet = {"downloadClient": "SABnzbd", "protocol": "usenet", "statusMessages": []}
    blocked_import = {
        **usenet,
        "id": 101,
        "movieId": 42,
        "downloadId": COMPLETED_ID,
        "title": VIDEO.parent.name,
        "outputPath": str(VIDEO.parent),
        "status": "completed",
        "size": DOWNLOAD_SIZE,
        "sizeleft": 0,
        "trackedDownloadStatus": "warning",
        "trackedDownloadState": os.environ.get("TRACKED_DOWNLOAD_STATE", "importBlocked"),
    }
    if (FIXTURE / "missing-movie").exists():
        del blocked_import["movieId"]
    active_download = {
        **usenet,
        "id": 102,
        "movieId": 43,
        "downloadId": UNFINISHED_ID,
        "title": "Unfinished Movie",
        "outputPath": str(VIDEO.parent.parent / "Unfinished.Movie"),
        "status": "downloading",
        "size": 2000,
        "sizeleft": 1000,
        "trackedDownloadStatus": "ok",
        "trackedDownloadState": "downloading",
    }
    if (FIXTURE / "removed").exists() or (FIXTURE / "queue-hidden").exists():
        return page(active_download)
    if IMPORTS:
        if (FIXTURE / "drop-reply").exists():
            # Recovery must also work when the original queue row is gone.
            return page(active_download)
        # A second movie in the same download has its own queue row and job.
        new_movie = {
            **active_download,
            "id": 103,
            "movieId": 44,
            "downloadId": COMPLETED_ID,
            "outputPath": str(VIDEO.parent),
            "title": "New Movie",
        }
        return page(blocked_import, active_download, new_movie)
    return page(blocked_import, active_download)


def completed_download() -> dict[str, object]:
    return {
        "nzo_id": COMPLETED_ID,
        "name": VIDEO.parent.name,
        "status": "Completed",
        "storage": str(VIDEO if len(VIDEO_SIZES) == 1 else VIDEO.parent),
        "loaded": False,
        "time_added": 1788549636,
        "completed": 1788552041,
        "bytes": DOWNLOAD_SIZE,
        "category": "movies",
    }


def manual_import(path: Path, size: int) -> dict[str, object]:
    return {
        "movie": {"id": 42},
        "downloadId": COMPLETED_ID,
        "path": str(path),
        "relativePath": path.name,
        "size": size,
        "languages": [],
        "rejections": [
            {"reasonCode": "unableToParse", "type": "permanent", "reason": "Cannot parse filename"}
        ]
        if UPGRADE
        else [],
        # An unparseable file gets its quality from the grab.
        "quality": None if UPGRADE else {"quality": {"id": 1, "name": "HDTV-720p"}},
    }


def import_record(
    history_id: int, file_id: int, dropped_path: str, occurred_at: str
) -> dict[str, object]:
    return {
        "id": history_id,
        "eventType": "downloadFolderImported",
        "date": occurred_at,
        "movieId": MOVIE["id"],
        "sourceTitle": VIDEO.parent.name,
        "downloadId": COMPLETED_ID,
        "data": {
            "fileId": str(file_id),
            "droppedPath": dropped_path,
            "importedPath": "/movies/Example Movie (2026)/movie.mkv",
        },
    }


def import_history() -> dict[str, object]:
    # The older entry matches the movie, download and path but predates this repair.
    records = [import_record(50, 7, str(VIDEO), "2026-11-01T09:00:00Z")]
    if UPGRADE or (FIXTURE / "queue-hidden").exists() or (FIXTURE / "removed").exists():
        records.append(
            {
                "id": 49,
                "movieId": 42,
                "eventType": "grabbed",
                "date": "2026-11-02T09:00:00Z",
                "sourceTitle": VIDEO.parent.name,
                "downloadId": COMPLETED_ID,
                "quality": QUALITY,
                "data": {"releaseSource": "Search", "indexer": "fixture"},
            }
        )
    if IMPORTS:
        (FIXTURE / "history-checked").touch()
        if (FIXTURE / "publish-import").exists():
            submitted = IMPORTS[-1]
            (selected,) = submitted.request["files"]
            records.append(import_record(51, 8, selected["path"], submitted.occurred_at))
    return page(*records)


def manual_imports(query: dict[str, list[str]]) -> list[dict[str, object]] | None:
    if ARCHIVED_DOWNLOAD and "movieId" not in query and "downloadId" not in query:
        folder = Path(query["folder"][0])
        return [
            {**manual_import(path, path.stat().st_size), "downloadId": None}
            for path in sorted(folder.rglob("*.mkv"))
        ]
    if query.get("movieId") == ["42"] and query.get("downloadId") == [COMPLETED_ID]:
        return [manual_import(path, size) for path, size in VIDEO_SIZES.items()]
    return None


def library_movie() -> dict[str, object]:
    if (FIXTURE / "runtime-mismatch").exists():
        return {**MOVIE, "runtime": 12}
    if not UPGRADE:
        return MOVIE
    file_id = 9 if (FIXTURE / "changed").exists() else 7
    if (FIXTURE / "catalog-updated").exists():
        file_id = 8
    return {
        **MOVIE,
        "hasFile": True,
        "qualityProfileId": 2,
        "movieFile": {
            "id": file_id,
            "movieId": 42,
            "dateAdded": "2026-11-01T09:00:00Z",
            "quality": QUALITY,
            "languages": [{"id": 1, "name": "English"}],
        },
    }


def blocklist() -> dict[str, object]:
    if not (FIXTURE / "blocked").exists():
        return page()
    return page(
        {
            "movieId": 42,
            "sourceTitle": VIDEO.parent.name,
            "indexer": "fixture",
            "date": "2026-11-03T12:00:00Z",
        }
    )


def response_for(path: str, query: dict[str, list[str]]) -> object | None:
    if path == "/fixture/removals":
        return REMOVALS
    if path == "/fixture/imports":
        return [submitted.request for submitted in IMPORTS]
    if path == "/api/v1/queue":
        return page()
    if path == "/api/v3/command/1":
        return QUEUED
    if path == "/api/v3/queue":
        return radarr_queue()
    if path == "/api/v3/qualityprofile/2":
        return {
            "id": 2,
            "upgradeAllowed": True,
            "items": [{**QUALITY, "allowed": True}],
            "formatItems": [{"name": "Prefer with Russian", "score": 17}],
        }
    if path == "/api/v3/blocklist":
        return blocklist()
    if path == "/api/v3/movie/42":
        return library_movie()
    # When a queue entry loses its movie ID, Repairr searches by download ID alone.
    if (
        path == "/api/v3/history"
        and query.get("downloadId") == [COMPLETED_ID]
        and "movieIds" not in query
    ):
        return page() if (FIXTURE / "missing-movie").exists() else import_history()
    if (
        path == "/api/v3/history"
        and query.get("movieIds") == ["42"]
        and query.get("downloadId") == [COMPLETED_ID]
    ):
        return import_history()
    if path == "/api/v3/manualimport":
        return manual_imports(query)

    if path == "/api" and query.get("nzo_ids") == [COMPLETED_ID]:
        if (FIXTURE / "download-expired").exists():
            return {"history": {"slots": []}}
        return {"history": {"slots": [completed_download()]}}
    if path == "/api" and query.get("nzo_ids") == [UNFINISHED_ID]:
        return {"history": {"slots": []}}
    return None


class Handler(BaseHTTPRequestHandler):
    def do_DELETE(self) -> None:
        if urlsplit(self.path).path != "/api/v3/queue/101":
            self.send_error(404)
            return
        query = parse_qs(urlsplit(self.path).query)
        REMOVALS.append({"id": 101, "blocklist": query["blocklist"] == ["true"]})
        if (FIXTURE / "reject-removal").exists():
            self.send_error(409, "fixture rejected removal")
            return
        (FIXTURE / "removed").touch()
        if (FIXTURE / "drop-removal-reply").exists():
            self.close_connection = True
            return
        if (FIXTURE / "fail-removal-confirmation").exists():
            (FIXTURE / "queue-unavailable").touch()
        self.send_json({})

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if request.path == "/api/v3/queue" and (FIXTURE / "queue-unavailable").exists():
            self.send_error(503)
            return
        payload = response_for(request.path, parse_qs(request.query))
        if payload is None:
            # Movie 43 has no collection endpoints. Fetching its facts would fail the scan.
            self.send_error(404)
            return

        self.send_json(payload)

    def do_POST(self) -> None:
        if self.path != "/api/v3/command":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        IMPORTS.append(SubmittedImport(request, datetime.now(UTC).isoformat(timespec="seconds")))
        if (FIXTURE / "drop-reply").exists():
            # The command is already recorded. Close without sending HTTP headers.
            self.close_connection = True
            return
        self.send_json(QUEUED)

    def send_json(self, payload: object) -> None:
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


HTTPServer(("127.0.0.1", 7878), Handler).serve_forever()
