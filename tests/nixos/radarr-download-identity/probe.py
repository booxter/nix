"""Exercise Radarr's import history, upgrade decisions and release parsing."""

import argparse
import socket
import subprocess
import threading
from urllib.parse import urlencode

from downloads import DOWNLOAD_ID, SOURCE, Api, Transmission, wait_for
from torznab import BASE_URL, OTHER_TORRENT, TITLE, TORRENT, Indexer, info_hash


def radarr():
    return Api("http://127.0.0.1:7878/api/v3/", "radarr-identity-test-key")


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
    api = radarr()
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
    api = radarr()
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
    api = radarr()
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
    api = radarr()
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

    client = Transmission("radarr")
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
