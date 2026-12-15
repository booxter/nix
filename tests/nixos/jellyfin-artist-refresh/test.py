# ruff: noqa: F821
artist = "/srv/music/Artist"
track = f"{artist}/Album/track.flac"

with subtest("Jellyfin knows the artist directory but has no albums"):
    machine.succeed(f"mkdir -p {artist} && cp /etc/artist.nfo {artist}/")
    setup_music_library("/srv/music")
    items = api("Items?Recursive=true&IncludeItemTypes=MusicArtist,MusicAlbum&Fields=Path")["Items"]
    artists = [item.get("Path") for item in items if item["Type"] == "MusicArtist"]
    assert artist in artists, items
    assert not any(item["Type"] == "MusicAlbum" for item in items), items
    assert not tracks()

with subtest("Report the artist directory after adding the first track"):
    machine.succeed(
        f"mkdir {artist}/Album && ffmpeg -v error -f lavfi -i anoisesrc=r=44100:seed=1 -t 10 "
        f"-metadata artist=Artist -metadata album=Album -sample_fmt s16 -c:a flac {track}"
    )
    api(
        "Library/Media/Updated",
        method="POST",
        data={"Updates": [{"Path": artist, "UpdateType": "Created"}]},
    )

with subtest("The artist notification discovers the track without a full scan"):
    wait_for_track(track)
