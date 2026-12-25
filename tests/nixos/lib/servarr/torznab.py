"""The client learns the info hash only when it fetches the torrent."""

import hashlib
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import bencodepy

BASE_URL = "http://127.0.0.1:9092"
TITLE = "Reflink.Movie.2020.1080p.BluRay.REMUX-TEST"
INFO = {
    b"length": 1,
    b"name": b"opaque-download.mkv",
    b"piece length": 16384,
    b"pieces": hashlib.sha1(b"x", usedforsecurity=False).digest(),
}
TORRENT = bencodepy.encode({b"info": INFO})
OTHER_TORRENT = bencodepy.encode({b"info": INFO | {b"name": b"another-release.mkv"}})


def info_hash(torrent):
    info = bencodepy.decode(torrent)[b"info"]
    return hashlib.sha1(bencodepy.encode(info), usedforsecurity=False).hexdigest().upper()


def capabilities():
    caps = ET.Element("caps")
    searching = ET.SubElement(caps, "searching")
    ET.SubElement(searching, "search", available="yes", supportedParams="q")
    ET.SubElement(searching, "movie-search", available="yes", supportedParams="tmdbid,q")
    ET.SubElement(searching, "audio-search", available="yes", supportedParams="artist,album,q")
    categories = ET.SubElement(caps, "categories")
    ET.SubElement(categories, "category", id="2000", name="Movies")
    ET.SubElement(categories, "category", id="3000", name="Audio")
    return ET.tostring(caps)


def results(title, category):
    rss = ET.Element("rss", version="2.0")
    item = ET.SubElement(ET.SubElement(rss, "channel"), "item")
    url = BASE_URL + "/movie.torrent"
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "guid").text = url
    ET.SubElement(item, "link").text = url
    ET.SubElement(item, "pubDate").text = "Thu, 01 Jan 2026 00:00:00 GMT"
    ET.SubElement(item, "enclosure", url=url, length="100000000", type="application/x-bittorrent")
    for name, value in (("category", category), ("seeders", "10"), ("tmdbid", "1")):
        ET.SubElement(item, "{http://torznab.com/schemas/2015/feed}attr", name=name, value=value)
    return ET.tostring(rss)


class Indexer(ThreadingHTTPServer):
    def __init__(self, title=TITLE, category="2000"):
        super().__init__(("127.0.0.1", 9092), Handler)
        self.title = title
        self.category = category
        self.downloads = 0
        self.torrent = TORRENT


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        request = urlsplit(self.path)
        if request.path == "/movie.torrent":
            self.server.downloads += 1
            body = self.server.torrent
            content_type = "application/x-bittorrent"
        else:
            if parse_qs(request.query).get("t") == ["caps"]:
                body = capabilities()
            else:
                body = results(self.server.title, self.server.category)
            content_type = "application/xml"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
