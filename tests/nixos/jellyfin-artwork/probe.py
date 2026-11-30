"""Exercise real Jellyfin image providers against local TMDb and AudioDB servers."""

import hashlib
import json
import os
import shutil
import sys
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

PERIODIC_MOVIES = {"Late": 9597, "Partial": 9598, "Unavailable": 9599}


def available_artwork(title, available):
    if title == "Unavailable":
        return False, False
    if title == "Late":
        return available, available
    if title == "Partial":
        return True, available
    return True, True


def serve(fixtures):
    available = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/available":
                self.send_error(404)
                return

            available.set()
            self.send_body(b"{}", "application/json")

        def do_GET(self):
            path = urlsplit(self.path).path
            if path.startswith("/images/"):
                image = fixtures / Path(path).name
                self.send_body(image.read_bytes(), "image/png")
                return

            if path == "/3/configuration":
                result = {
                    "images": {
                        "base_url": "http://127.0.0.1:18080/images/",
                        "secure_base_url": "http://127.0.0.1:18080/images/",
                        "poster_sizes": ["original"],
                        "backdrop_sizes": ["original"],
                        "logo_sizes": ["original"],
                        "profile_sizes": ["original"],
                        "still_sizes": ["original"],
                    }
                }
            elif path.startswith("/3/movie/"):
                movie_id = int(path.rsplit("/", 1)[1])
                title = next(
                    (title for title, tmdb_id in PERIODIC_MOVIES.items() if tmdb_id == movie_id),
                    "Replacement",
                )
                primary, secondary = available_artwork(title, available.is_set())
                result = {
                    "id": movie_id,
                    "title": "Artwork Fixture",
                    "original_title": "Artwork Fixture",
                    "release_date": "1991-07-31",
                    "adult": False,
                    "images": {
                        "posters": [image_info("poster.png", 64, 96)] if primary else [],
                        "backdrops": [image_info("backdrop.png", 96, 64)] if secondary else [],
                        "logos": [],
                    },
                    "credits": {"cast": [], "crew": []},
                    "releases": {"countries": []},
                    "videos": {"results": []},
                }
            elif path == "/3/tv/9595/season/1/episode/1":
                result = {
                    "id": 9596,
                    "name": "Artwork Episode",
                    "season_number": 1,
                    "episode_number": 1,
                    "images": {"stills": [image_info("poster.png", 64, 96)]},
                }
            elif path.endswith("/album-mb.php"):
                group_id = parse_qs(urlsplit(self.path).query)["i"][0]
                title = next(
                    (
                        title
                        for title in PERIODIC_MOVIES
                        if str(uuid5(NAMESPACE_URL, title)) == group_id
                    ),
                    "Replacement",
                )
                primary, secondary = available_artwork(title, available.is_set())
                album = {}
                if primary:
                    album["strAlbumThumb"] = "http://127.0.0.1:18080/images/poster.png"
                if secondary:
                    album["strAlbumCDart"] = "http://127.0.0.1:18080/images/backdrop.png"
                result = {"album": [album]}
            else:
                self.send_error(404)
                return

            self.send_body(json.dumps(result).encode(), "application/json")

        def send_body(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(("127.0.0.1", 18080), Handler).serve_forever()


def image_info(name, width, height):
    return {
        "file_path": "/" + name,
        "width": width,
        "height": height,
        "aspect_ratio": width / height,
        "iso_639_1": None,
        "vote_average": 5,
        "vote_count": 1,
    }


class Api:
    def __init__(self):
        self.token = ""
        self.user = ""

    def request(self, path, payload=None, method=None):
        authorization = (
            'MediaBrowser Client="artwork-test", Device="test", DeviceId="test", Version="1"'
        )
        if self.token:
            authorization += f', Token="{self.token}"'
        request = Request(
            "http://127.0.0.1:8096/" + path,
            data=None if payload is None else json.dumps(payload).encode(),
            method=method,
            headers={"Authorization": authorization, "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else None

    def bootstrap(self):
        user = self.request("Startup/FirstUser")
        self.request("Startup/Complete", method="POST")
        auth = self.request("Users/AuthenticateByName", {"Username": user["Name"]})
        self.token = auth["AccessToken"]
        self.user = auth["User"]["Id"]

    def scan(self):
        def scan_task():
            return next(
                task for task in self.request("ScheduledTasks") if task["Key"] == "RefreshLibrary"
            )

        previous = scan_task().get("LastExecutionResult")
        self.request("Library/Refresh", method="POST")
        wait_for(
            lambda: (
                scan_task()["State"] == "Idle"
                and scan_task().get("LastExecutionResult") != previous
            ),
            "library scan completion",
        )
        assert scan_task()["LastExecutionResult"]["Status"] == "Completed"

    def images(self, item_id):
        return self.request(f"Items/{item_id}/Images")

    def add_library(self, name, collection_type, type_options):
        self.request(
            "Library/VirtualFolders?"
            + urlencode({"name": name, "collectionType": collection_type}),
            {
                "LibraryOptions": {
                    "PathInfos": [{"Path": f"/srv/{name.lower()}"}],
                    "EnableRealtimeMonitor": False,
                    "SaveLocalMetadata": True,
                    "MetadataSavers": [],
                    "AutomaticRefreshIntervalDays": 14,
                    "TypeOptions": type_options,
                }
            },
        )


def type_options(item_type, provider=None, images=()):
    return {
        "Type": item_type,
        "MetadataFetchers": [],
        "ImageFetchers": [provider] if provider else [],
        "ImageOptions": [
            {"Type": image_type, "Limit": int(image_type in images), "MinWidth": 0}
            for image_type in ["Primary", "Backdrop", "Disc", "Logo", "Thumb"]
        ],
    }


def wait_for(predicate, description):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {description}")


def write_nfo(path, root, title, provider, provider_id):
    nfo = ET.Element(root)
    ET.SubElement(nfo, "title").text = title
    ET.SubElement(nfo, "uniqueid", {"type": provider, "default": "true"}).text = provider_id
    ET.ElementTree(nfo).write(path)


def add_media(fixtures, item_type, title):
    if item_type == "Movie":
        directory = Path("/srv/movies") / title
        directory.mkdir()
        media = directory / f"{title}.mkv"
        source = fixtures / "movie.mkv"
        write_nfo(
            directory / "movie.nfo", "movie", title, "tmdb", str(PERIODIC_MOVIES.get(title, 9595))
        )
    elif item_type == "Episode":
        series = Path("/srv/shows") / title
        directory = series / "Season 01"
        directory.mkdir(parents=True)
        media = directory / "S01E01.mkv"
        source = fixtures / "movie.mkv"
        write_nfo(series / "tvshow.nfo", "tvshow", title, "tmdb", "9595")
    else:
        directory = Path("/srv/music/Fixture Artist") / title
        directory.mkdir(parents=True)
        media = directory / "Track.flac"
        source = fixtures / f"{title}.flac"
        write_nfo(
            directory / "album.nfo",
            "album",
            title,
            "MusicBrainzReleaseGroup",
            str(uuid5(NAMESPACE_URL, title)),
        )

    shutil.copyfile(source, media)
    old_time = time.time() - 3600
    os.utime(media, (old_time, old_time))
    os.utime(directory, (old_time, old_time))
    directory.chmod(0o777)
    return media


def image_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def item_ids(api, item_type, media):
    items = api.request(f"Items?Recursive=true&IncludeItemTypes={item_type}&Fields=Path")["Items"]
    ids_by_path = {Path(item["Path"]): item["Id"] for item in items}
    return {
        title: ids_by_path[path.parent if item_type == "MusicAlbum" else path]
        for title, path in media.items()
    }


def check_replacements(api, fixtures, item_type, media, required_images):
    ids = item_ids(api, item_type, media)
    images = {
        title: {image["ImageType"]: Path(image["Path"]) for image in api.images(ids[title])}
        for title in media
    }
    for title in media:
        assert required_images <= images[title].keys(), (item_type, title, images[title])
    shutil.copyfile(fixtures / "custom.png", images["Custom"]["Primary"])
    custom_hash = image_hash(images["Custom"]["Primary"])
    unchanged_hash = image_hash(images["Unchanged"]["Primary"])
    unchanged_mtime = images["Unchanged"]["Primary"].stat().st_mtime_ns

    # Directory timestamps, like media timestamps, must differ by more than a second.
    time.sleep(2)
    for title in ["Missing", "Custom"]:
        for image_type in required_images:
            if title == "Missing" or image_type != "Primary":
                images[title][image_type].unlink()
        replacement = media[title].with_suffix(".replacement")
        shutil.copyfile(media[title], replacement)
        replacement.replace(media[title])

    api.scan()
    assert item_ids(api, item_type, media) == ids
    for title in ["Missing", "Custom"]:
        current = {image["ImageType"] for image in api.images(ids[title])}
        assert required_images <= current, (item_type, title, current)
    assert image_hash(images["Custom"]["Primary"]) == custom_hash
    assert image_hash(images["Unchanged"]["Primary"]) == unchanged_hash
    assert images["Unchanged"]["Primary"].stat().st_mtime_ns == unchanged_mtime
    print(f"Ordinary scan recovered {item_type} replacement artwork", flush=True)


def check_periodic_refresh(api, fixtures, required):
    media = {
        item_type: {title: add_media(fixtures, item_type, title) for title in PERIODIC_MOVIES}
        for item_type in ["Movie", "MusicAlbum"]
    }
    api.scan()
    ids = {item_type: item_ids(api, item_type, items) for item_type, items in media.items()}
    preserved = []
    for item_type, items in ids.items():
        for title, item_id in items.items():
            images = api.images(item_id)
            expected = {"Primary"} if title == "Partial" else set()
            assert {image["ImageType"] for image in images} == expected, (item_type, title, images)
            if title == "Partial":
                image = Path(images[0]["Path"])
                shutil.copyfile(fixtures / "custom.png", image)
                preserved.append((image, image_hash(image), image.stat().st_mtime_ns))

    with urlopen(Request("http://127.0.0.1:18080/available", method="POST"), timeout=30):
        pass

    # Provider caches expire before the library's 14-day refresh is due.
    time.clock_settime(time.CLOCK_REALTIME, time.time() + 13 * 86400)
    api.scan()
    for item_type, items in ids.items():
        for title, item_id in items.items():
            expected = {"Primary"} if title == "Partial" else set()
            current = {image["ImageType"] for image in api.images(item_id)}
            assert current == expected, ("before expiry", item_type, title, current)

    time.clock_settime(time.CLOCK_REALTIME, time.time() + 2 * 86400)
    api.scan()
    for item_type, items in ids.items():
        assert item_ids(api, item_type, media[item_type]) == items
        for title, item_id in items.items():
            expected = set() if title == "Unavailable" else required[item_type]
            current = {image["ImageType"] for image in api.images(item_id)}
            assert current == expected, ("after expiry", item_type, title, current)

    for path, original_hash, original_mtime in preserved:
        assert image_hash(path) == original_hash
        assert path.stat().st_mtime_ns == original_mtime
    print("Periodic refresh recovered late artwork and preserved existing images", flush=True)


def check(fixtures):
    api = Api()
    api.bootstrap()
    required = {
        "Movie": {"Primary", "Backdrop"},
        "Episode": {"Primary"},
        "MusicAlbum": {"Primary", "Disc"},
    }
    media = {
        item_type: {
            title: add_media(fixtures, item_type, title)
            for title in ["Missing", "Custom", "Unchanged"]
        }
        for item_type in required
    }
    api.add_library("Movies", "movies", [type_options("Movie", "TheMovieDb", required["Movie"])])
    api.add_library(
        "Shows",
        "tvshows",
        [
            type_options("Series"),
            type_options("Season"),
            type_options("Episode", "TheMovieDb", required["Episode"]),
        ],
    )
    api.add_library(
        "Music",
        "music",
        [
            type_options("MusicArtist"),
            type_options("Audio"),
            type_options("MusicAlbum", "TheAudioDB", required["MusicAlbum"]),
        ],
    )
    api.scan()
    for item_type, items in media.items():
        check_replacements(api, fixtures, item_type, items, required[item_type])
    check_periodic_refresh(api, fixtures, required)


if __name__ == "__main__":
    action, fixture_directory = sys.argv[1:]
    if action == "serve":
        serve(Path(fixture_directory))
    else:
        check(Path(fixture_directory))
