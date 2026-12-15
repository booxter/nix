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


def fetch_segment(play, index, bitrate=500_000):
    query = urlencode(
        {
            "deviceId": device,
            "mediaSourceId": play["MediaSourceId"],
            "playSessionId": play["PlaySessionId"],
            "videoCodec": "h264",
            "videoBitRate": bitrate,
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


def current_session():
    return next(s for s in api("Sessions") if s["Id"] == session_id)


def encode(play, bitrate=500_000):
    # Wait for this encoder's last update. An older exit in the journal
    # says nothing about whether this playback's bitrate has settled.
    journal = machine.succeed("journalctl -u jellyfin -n1 --show-cursor --no-pager -o cat")
    cursor = journal.rsplit("-- cursor: ", 1)[1].strip()
    fetch_segment(play, 0, bitrate=bitrate)
    machine.wait_until_succeeds(
        f"journalctl -u jellyfin --after-cursor={shlex.quote(cursor)} -o cat "
        "| grep -F 'FFmpeg exited with code 0'"
    )


def assert_playing(play):
    session = current_session()
    assert session["NowPlayingItem"]["Id"] == play["ItemId"], session
    assert session["PlayState"]["PlayMethod"] == play["PlayMethod"], session
    return session.get("TranscodingInfo")


def assert_idle():
    session = current_session()
    assert not session.get("NowPlayingItem") and not session.get("TranscodingInfo"), session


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
    # Disable simulated progress for the first item. Its timer could otherwise
    # erase the encoder output before the test sends its deliberate late report.
    api("Sessions/Playing", method="POST", data={**earlier, "IsPaused": True})
    current = playback(movies["Current"], "Transcode")
    assert earlier["PlaySessionId"] != current["PlaySessionId"]
    encode(current)
    api("Sessions/Playing", method="POST", data=current)
    api("Sessions/Playing/Progress", method="POST", data=current)
    before = assert_playing(current)
    assert before and before["Bitrate"] > 0, before

with subtest("a late DirectPlay report during a transcode"):
    api("Sessions/Playing/Progress", method="POST", data={**earlier, "IsPaused": True})
    if PATCHED:
        assert assert_playing(current)["Bitrate"] == before["Bitrate"]
        assert not current_session()["PlayState"]["IsPaused"]
    api("Sessions/Playing/Progress", method="POST", data=current)
    after = assert_playing(current)
    if PATCHED:
        assert after and after["Bitrate"] == before["Bitrate"], after
    else:
        assert after is None, f"Bug did not reproduce: transcode details survived: {after}"
    fetch_segment(current, 1)

if PATCHED:
    with subtest("a replay of the same item starts before its encoder and has its own output"):
        replay = playback(movies["Current"], "Transcode")
        assert replay["PlaySessionId"] != current["PlaySessionId"]
        api("Sessions/Playing", method="POST", data=replay)
        assert assert_playing(replay) is None
        api("Sessions/Playing/Progress", method="POST", data=replay)
        assert assert_playing(replay) is None
        api(
            "Sessions/Playing/Progress",
            method="POST",
            data={"PlaySessionId": replay["PlaySessionId"]},
        )
        assert assert_playing(replay) is None

        encode(replay, bitrate=250_000)
        replay_rate = assert_playing(replay)["Bitrate"]
        assert 0 < replay_rate < before["Bitrate"], replay_rate

        # Start another encoder on this device while the replay owns the player.
        other = playback(movies["Earlier"], "Transcode")
        encode(other, bitrate=750_000)
        assert assert_playing(replay)["Bitrate"] == replay_rate

    with subtest("old progress and stop for the same item leave the replay running"):
        api("Sessions/Playing/Progress", method="POST", data={**current, "IsPaused": True})
        api("Sessions/Playing/Stopped", method="POST", data=current)
        assert assert_playing(replay)["Bitrate"] == replay_rate
        assert not current_session()["PlayState"]["IsPaused"]
        fetch_segment(replay, 1, bitrate=250_000)

    with subtest("a stopped playback cannot be revived by progress"):
        api("Sessions/Playing/Stopped", method="POST", data=replay)
        assert_idle()
        api("Sessions/Playing/Progress", method="POST", data=replay)
        assert_idle()

    with subtest("a client without playback ids can still start, pause and stop"):
        legacy = {"ItemId": movies["Earlier"], "PlayMethod": "DirectPlay"}
        api("Sessions/Playing", method="POST", data=legacy)
        api("Sessions/Playing/Progress", method="POST", data={**legacy, "IsPaused": True})
        assert assert_playing(legacy) is None
        assert current_session()["PlayState"]["IsPaused"]
        api("Sessions/Playing/Stopped", method="POST", data=legacy)
        assert_idle()

    with subtest("an omitted play method stays unknown until the client supplies one"):
        omitted = {"ItemId": movies["Current"], "IsPaused": True}
        api("Sessions/Playing", method="POST", data=omitted)
        assert current_session()["PlayState"].get("PlayMethod") is None
        api(
            "Sessions/Playing/Progress", method="POST", data={**omitted, "PlayMethod": "DirectPlay"}
        )
        api("Sessions/Playing/Progress", method="POST", data=omitted)
        assert current_session()["PlayState"]["PlayMethod"] == "DirectPlay"
        api("Sessions/Playing/Stopped", method="POST", data=omitted)
        assert_idle()
