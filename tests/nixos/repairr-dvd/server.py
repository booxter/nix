"""Serve the Radarr and download-client boundaries around the real repair pipeline."""

import json
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path("/srv/downloads/Menu.Movie.2026")
DOWNLOAD = "SABnzbd_nzo_dvd"
SIZE = sum(path.stat().st_size for path in ROOT.rglob("*") if path.is_file())
MOVIE = {"id": 42, "tmdbId": 123456, "title": "Menu Movie", "year": 2026, "runtime": 1}
QUALITY = {"quality": {"id": 8, "name": "DVD"}, "revision": {"version": 1, "real": 0}}
LANGUAGES = [{"id": 1, "name": "English"}]


def manual_imports(query):
    images = sorted(ROOT.glob("*.iso"))
    if not images:
        return []
    if "downloadId" in query or "movieId" in query:
        return [
            {
                "path": str(path),
                "relativePath": path.name,
                "size": path.stat().st_size,
                "movie": MOVIE,
                "downloadId": DOWNLOAD,
            }
            for path in images
        ]
    folder = Path(query["folder"][0])
    return [
        {
            "path": str(path),
            "relativePath": str(path.relative_to(folder)),
            "size": path.stat().st_size,
            "movie": None,
        }
        for path in sorted(folder.rglob("*.VOB"))
    ]


def history():
    records = [
        {
            "id": 1,
            "movieId": 42,
            "downloadId": DOWNLOAD,
            "eventType": "grabbed",
            "sourceTitle": ROOT.name,
            "date": "2026-11-01T09:00:00Z",
            "quality": QUALITY,
            "languages": LANGUAGES,
        }
    ]
    imported = Path("/var/lib/repairr/import.json")
    if imported.exists():
        command = json.loads(imported.read_text())
        records.append(
            {
                "id": 2,
                "movieId": 42,
                "downloadId": DOWNLOAD,
                "eventType": "downloadFolderImported",
                "sourceTitle": ROOT.name,
                "date": datetime.fromtimestamp(imported.stat().st_mtime, UTC).isoformat(),
                "quality": QUALITY,
                "languages": LANGUAGES,
                "data": {
                    "fileId": "99",
                    "droppedPath": command["files"][0]["path"],
                    "importedPath": "/movies/Menu Movie/movie.mkv",
                },
            }
        )
    return records


class Handler(BaseHTTPRequestHandler):
    def send_json(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        request = urlsplit(self.path)
        query = parse_qs(request.query)
        path = request.path
        if path == "/api/v3/movie/42":
            self.send_json(MOVIE)
        elif path == "/api/v1/queue":
            self.send_json({"page": 1, "pageSize": 250, "totalRecords": 0, "records": []})
        elif path == "/api/v3/queue":
            self.send_json(
                {
                    "page": 1,
                    "pageSize": 250,
                    "totalRecords": 1,
                    "records": [
                        {
                            "id": 101,
                            "movieId": 42,
                            "downloadId": DOWNLOAD,
                            "title": ROOT.name,
                            "outputPath": str(ROOT),
                            "status": "completed",
                            "size": SIZE,
                            "sizeleft": 0,
                            "protocol": "usenet",
                            "downloadClient": "SABnzbd",
                            "statusMessages": [],
                            "trackedDownloadStatus": "warning",
                            "trackedDownloadState": "importBlocked",
                        }
                    ],
                }
            )
        elif path == "/api/v3/history":
            records = history()
            self.send_json(
                {"page": 1, "pageSize": 250, "totalRecords": len(records), "records": records}
            )
        elif path == "/api/v3/manualimport":
            self.send_json(manual_imports(query))
        elif path == "/api/v3/command/1":
            self.send_json(
                {"id": 1, "name": "ManualImport", "status": "completed", "result": "successful"}
            )
        elif path == "/api" and query.get("nzo_ids") == [DOWNLOAD]:
            self.send_json(
                {
                    "history": {
                        "slots": [
                            {
                                "nzo_id": DOWNLOAD,
                                "name": ROOT.name,
                                "status": "Completed",
                                "storage": str(ROOT),
                                "loaded": False,
                                "time_added": 1788549636,
                                "completed": 1788552041,
                                "bytes": SIZE,
                                "category": "movies",
                            }
                        ]
                    }
                }
            )
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/v3/command":
            self.send_error(404)
            return
        command = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Path("/var/lib/repairr/import.json").write_text(json.dumps(command))
        self.send_json(
            {"id": 1, "name": "ManualImport", "status": "completed", "result": "successful"}
        )


HTTPServer(("127.0.0.1", 7878), Handler).serve_forever()
