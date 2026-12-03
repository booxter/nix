# ruff: noqa: F821
# The NixOS driver and shared Jellyfin API helper supply globals.
from datetime import timedelta
from urllib.parse import urlencode


def movie_ids():
    items = api("Items?Recursive=true&IncludeItemTypes=Movie")["Items"]
    return {item["Name"]: item["Id"] for item in items}


def playback(item, method):
    info = api(f"Items/{item}/PlaybackInfo", method="POST", data={})
    return {
        "ItemId": item,
        "MediaSourceId": info["MediaSources"][0]["Id"],
        "PlaySessionId": info["PlaySessionId"],
        "PlayMethod": method,
    }


def fetch_segment(play, index):
    query = urlencode(
        {
            "deviceId": device,
            "mediaSourceId": play["MediaSourceId"],
            "playSessionId": play["PlaySessionId"],
            "videoCodec": "h264",
            "videoBitRate": 500_000,
            "segmentLength": 3,
            "runtimeTicks": index * 30_000_000,
            "actualSegmentLengthTicks": 30_000_000,
        }
    )
    url = f"http://127.0.0.1:8096/Videos/{play['ItemId']}/hls1/main/{index}.ts?{query}"
    command = [
        "curl",
        "-fsS",
        "--max-time",
        "30",
        "-H",
        f'Authorization: MediaBrowser Token="{token}"',
        "-o",
        "/dev/null",
        "-w",
        "%{size_download}",
        url,
    ]
    assert int(machine.succeed(shlex.join(command))) > 0


def assert_playing(play):
    session = next(s for s in api("Sessions") if s["Id"] == session_id)
    assert session["NowPlayingItem"]["Id"] == play["ItemId"], session
    assert session["PlayState"]["PlayMethod"] == play["PlayMethod"], session
    return session.get("TranscodingInfo")


machine.start()
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
token = ""
user = api("Startup/FirstUser")
api("Startup/Complete", method="POST")
login = api("Users/AuthenticateByName", method="POST", data={"Username": user["Name"]})
token = login["AccessToken"]
session_id = login["SessionInfo"]["Id"]
device = login["SessionInfo"]["DeviceId"]

api(
    "Library/VirtualFolders?name=Movies&collectionType=movies&refreshLibrary=true",
    method="POST",
    data={
        "LibraryOptions": {
            "PathInfos": [{"Path": MOVIES}],
            "TypeOptions": [{"Type": "Movie", "MetadataFetchers": [], "ImageFetchers": []}],
        }
    },
)
retry(lambda _: set(movie_ids()) == {"Earlier", "Current"}, timeout=timedelta(seconds=120))
movies = movie_ids()

with subtest("a second playback on the same device has a real transcode bitrate"):
    earlier = playback(movies["Earlier"], "DirectPlay")
    api("Sessions/Playing", method="POST", data=earlier)
    current = playback(movies["Current"], "Transcode")
    assert earlier["PlaySessionId"] != current["PlaySessionId"]
    fetch_segment(current, 0)
    api("Sessions/Playing", method="POST", data=current)

    # Once encoding finishes, further encoder updates cannot mask the stale report.
    machine.wait_until_succeeds(
        "journalctl -u jellyfin -o cat | grep -F 'FFmpeg exited with code 0'"
    )
    api("Sessions/Playing/Progress", method="POST", data=current)
    before = assert_playing(current)
    assert before and before["Bitrate"] > 0, before

with subtest("a late DirectPlay report erases the current playback's bitrate"):
    api("Sessions/Playing/Progress", method="POST", data={**earlier, "IsPaused": True})
    api("Sessions/Playing/Progress", method="POST", data=current)
    after = assert_playing(current)
    assert after is None, f"Bug did not reproduce: transcode details survived: {after}"
    fetch_segment(current, 1)
    print(f"HLS still serves segments. Reported bitrate: {before['Bitrate']} bit/s -> missing.")
