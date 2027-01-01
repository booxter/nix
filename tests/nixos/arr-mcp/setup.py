"""Populate the actual Jellyfin library and a synthetic non-admin user."""

import json
import time
from pathlib import Path
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8096"
TOKEN = ""


def api(path, payload=None, *, method=None):
    authorization = (
        'MediaBrowser Client="MCP test", Device="Test", DeviceId="mcp-test", Version="1"'
    )
    if TOKEN:
        authorization += f', Token="{TOKEN}"'
    request = Request(
        BASE + path,
        data=None if payload is None else json.dumps(payload).encode(),
        method=method,
        headers={"Authorization": authorization, "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()
        return json.loads(body) if body else None


def main():
    global TOKEN  # noqa: PLW0603
    first = api("/Startup/FirstUser")
    api("/Startup/Complete", method="POST")
    TOKEN = api("/Users/AuthenticateByName", {"Username": first["Name"]})["AccessToken"]

    movie = Path(json.loads(Path("/tmp/radarr-results.json").read_text())[0])
    movie.with_suffix(".nfo").write_text(
        "<movie><title>Reflink Movie</title><year>2020</year>"
        '<uniqueid type="tmdb" default="true">1</uniqueid></movie>'
    )
    episode = Path(json.loads(Path("/tmp/sonarr-results.json").read_text())[0])
    series_dir = Path("/mnt/media/library/series")
    show = next(path for path in episode.parents if path.parent == series_dir)
    (show / "tvshow.nfo").write_text(
        "<tvshow><title>Reflink Series</title>"
        '<uniqueid type="tvdb" default="true">1</uniqueid></tvshow>'
    )

    for name, kind, path in (
        ("Movies", "movies", "/mnt/media/library/movies"),
        ("Series", "tvshows", "/mnt/media/library/series"),
    ):
        api(
            f"/Library/VirtualFolders?name={name}&collectionType={kind}&refreshLibrary=false",
            {
                "LibraryOptions": {
                    "PathInfos": [{"Path": path}],
                    "MetadataSavers": [],
                    "TypeOptions": [
                        {"Type": item_type, "MetadataFetchers": [], "ImageFetchers": []}
                        for item_type in ["Movie", "Series", "Season", "Episode"]
                    ],
                }
            },
        )
    api("/Library/Refresh", method="POST")

    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        items = api("/Items?Recursive=true&IncludeItemTypes=Movie,Series&Fields=ProviderIds")[
            "Items"
        ]
        if any(item.get("ProviderIds", {}).get("Tmdb") == "1" for item in items) and any(
            item.get("ProviderIds", {}).get("Tvdb") == "1" for item in items
        ):
            break
        time.sleep(1)
    else:
        raise AssertionError("Jellyfin did not scan both fixture titles with provider IDs")

    user = api("/Users/New", {"Name": "media-mcp", "Password": "synthetic-fixture-password"})
    policy = user["Policy"]
    policy.update(IsAdministrator=False, EnableAllFolders=True, EnableContentDeletion=False)
    api(f"/Users/{user['Id']}/Policy", policy)
    TOKEN = api(
        "/Users/AuthenticateByName",
        {"Username": "media-mcp", "Pw": "synthetic-fixture-password"},
    )["AccessToken"]
    assert not api("/Users/Me")["Policy"]["IsAdministrator"]
    token_file = Path("/run/jellyfin-test-user-token")
    token_file.touch(mode=0o600)
    token_file.write_text(TOKEN)


if __name__ == "__main__":
    main()
