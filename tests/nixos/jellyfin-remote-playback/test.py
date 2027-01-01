# ruff: noqa: F821
# The test driver and shared Jellyfin helpers supply machine, api, scan and token.
from urllib.parse import parse_qs, urlsplit

WAN_IP = "203.0.113.10"

config = api("System/Configuration")
config["RemoteClientBitrateLimit"] = 10_000_000
api("System/Configuration", method="POST", data=config)

network = api("System/Configuration/network")
network.update(
    EnableRemoteAccess=True, KnownProxies=["127.0.0.1"], LocalNetworkSubnets=["192.168.0.0/16"]
)
api("System/Configuration/network", method="POST", data=network)
machine.succeed("systemctl restart jellyfin")
# The public endpoint can answer during startup, before the authenticated
# API is ready. Wait for this invocation, not the previous server's log.
machine.wait_until_succeeds(
    "pid=$(systemctl show --property MainPID --value jellyfin.service); "
    'test "$pid" -gt 0 && '
    'journalctl -b -u jellyfin.service _PID="$pid" --no-pager -o cat | '
    "grep -q 'Main: Startup complete'"
)
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/System/Info/Public")

machine.succeed(
    f"install -Dm644 {FIXTURES}/movie.mp4 /srv/movies/Movie/movie.mp4",
    f"install -Dm644 {FIXTURES}/track.flac /srv/music/Album/track.flac",
)
api(
    "Library/VirtualFolders?name=Movies&collectionType=movies&refreshLibrary=false",
    method="POST",
    data={"LibraryOptions": {"PathInfos": [{"Path": "/srv/movies"}]}},
)
setup_music_library("/srv/music")


def item(item_type):
    items = api(f"Items?Recursive=true&IncludeItemTypes={item_type}")["Items"]
    assert len(items) == 1, items
    return items[0]["Id"]


def playback(item_id, *, remote=False):
    result = api(
        f"Items/{item_id}/PlaybackInfo",
        method="POST",
        forwarded_for=WAN_IP if remote else None,
        data={
            "MaxStreamingBitrate": 20_000_000,
            "DeviceProfile": {
                "MaxStreamingBitrate": 20_000_000,
                "DirectPlayProfiles": [
                    {
                        "Type": "Video",
                        "Container": "mp4",
                        "VideoCodec": "mpeg4",
                        "AudioCodec": "aac",
                    },
                    {"Type": "Audio", "Container": "flac", "AudioCodec": "flac"},
                ],
                "TranscodingProfiles": [
                    {
                        "Type": "Video",
                        "Container": "mp4",
                        "VideoCodec": "h264",
                        "AudioCodec": "aac",
                        "Context": "Streaming",
                        "Protocol": "http",
                    }
                ],
            },
        },
    )
    assert not result.get("ErrorCode"), result
    assert len(result["MediaSources"]) == 1, result
    return result["MediaSources"][0]


movie_id = item("Movie")
with subtest("LAN playback of a compatible below-limit video stays direct"):
    lan = playback(movie_id)
    assert lan["Bitrate"] < 10_000_000, lan
    assert lan["SupportsDirectPlay"], lan

with subtest("remote playback negotiates video encoding, not remuxing"):
    remote = playback(movie_id, remote=True)
    assert not remote["SupportsDirectPlay"], remote
    assert not remote["SupportsDirectStream"], remote
    assert remote["SupportsTranscoding"], remote
    url = remote["TranscodingUrl"]
    query = {key.lower(): value for key, value in parse_qs(urlsplit(url).query).items()}
    assert query.get("allowvideostreamcopy") == ["false"], remote
    assert query.get("allowaudiostreamcopy") != ["false"], remote

    # Exercise the returned streaming URL. The original video is MPEG-4 Part 2;
    # receiving H.264 demonstrates that the video is encoded rather than copied.
    machine.succeed(
        "curl --fail --silent --show-error --max-time 60 "
        + shlex.join(
            [
                "-H",
                f"X-Forwarded-For: {WAN_IP}",
                f"http://127.0.0.1:8096{url}",
                "-o",
                "/tmp/remote.mp4",
            ]
        )
    )
    assert (
        machine.succeed(
            "ffprobe -v error -select_streams v:0 -show_entries stream=codec_name "
            "-of csv=p=0 /tmp/remote.mp4"
        ).strip()
        == "h264"
    )

with subtest("remote music remains eligible for direct play"):
    audio_id = item("Audio")
    assert playback(audio_id)["SupportsDirectPlay"]
    assert playback(audio_id, remote=True)["SupportsDirectPlay"]
