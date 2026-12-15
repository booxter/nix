# ruff: noqa: F821
def connect_lidarr():
    api("Auth/Keys?app=Lidarr", method="POST")
    key = next(k["AccessToken"] for k in api("Auth/Keys")["Items"] if k["AppName"] == "Lidarr")
    command = (
        "curl -fsS -H 'X-Api-Key: reflink-test-api-key' http://127.0.0.1:8686/api/v1/notification"
    )
    machine.wait_until_succeeds(command)
    providers = json.loads(machine.succeed(command + "/schema"))
    provider = next(p for p in providers if p["implementation"] == "MediaBrowser")
    provider.pop("id", None)
    provider.update(name="Jellyfin", onReleaseImport=True, onTrackRetag=True)
    settings = {
        "host": "127.0.0.1",
        "port": 18096,
        "useSsl": False,
        "apiKey": key,
        "notify": False,
        "updateLibrary": True,
    }
    for field in provider["fields"]:
        if field["name"] in settings:
            field["value"] = settings[field["name"]]
    machine.succeed(command + " --json " + shlex.quote(json.dumps(provider)))


def make_track(path, seed):
    machine.succeed(
        f"ffmpeg -v error -f lavfi -i anoisesrc=r=44100:seed={seed} "
        f"-t 10 -metadata title='Original {seed}' -sample_fmt s16 -c:a flac {shlex.quote(path)}"
    )


def jellyfin_title(path):
    items = api("Items?Recursive=true&IncludeItemTypes=Audio&Fields=Path")["Items"]
    return next(item["Name"] for item in items if item["Path"] == path)


def file_title(path):
    return machine.succeed(
        "ffprobe -v error -show_entries format_tags=title "
        f"-of default=nk=1:nw=1 {shlex.quote(path)}"
    ).strip()


library = "/mnt/media/library/music"
with subtest("Only a notification can discover a new track"):
    machine.wait_for_unit("nginx.service")
    if populated:
        machine.succeed(
            f"cd {library} && mkdir 'Reflink Artist' Other && "
            "cp /etc/artist.nfo 'Reflink Artist/' && chown lidarr:lidarr 'Reflink Artist'"
        )
        make_track(f"{library}/Other/first.flac", 2)

    setup_music_library("/srv/music")
    if populated:
        assert tracks() == ["/srv/music/Other/first.flac"]
        # A refresh of the entire music root would pick this up too.
        make_track(f"{library}/Other/second.flac", 3)
    else:
        assert not tracks()
    connect_lidarr()

with subtest("Lidarr imports a new release"):
    source = "/mnt/media/torrents/lidarr/Reflink Track.flac"
    make_track(source, 1)
    # Lidarr uses replaceExistingFiles to classify the import as a new download.
    destination = machine.succeed(
        "cd /etc && python3 -c 'from arr_import import import_track; "
        "print(import_track(hardlinks=False, replace_existing=True))'",
        timeout=240,
    ).strip()

with subtest("Jellyfin discovers the imported track without a manual scan"):
    track = destination.replace(library, "/srv/music", 1)
    try:
        wait_for_track(track)
    except AssertionError:
        print(machine.succeed("cat /run/nginx/updates.log"))
        raise

if populated:
    with subtest("The import leaves the other artist untouched"):
        other = "/srv/music/Other/second.flac"
        assert other not in tracks(), "The import also refreshed the other artist"
        scan()
        assert other in tracks(), "The control track was unreadable"

    with subtest("Lidarr rewrites only the library copy's title"):
        assert jellyfin_title(track) == "Original 1"
        machine.succeed(
            "cd /etc && python3 -c 'from arr_import import retag_artist; retag_artist()'"
        )
        assert file_title(destination) == "Reflink Track"
        assert file_title(source) == "Original 1"

    def title_updated(last_attempt):
        title = jellyfin_title(track)
        if title == "Reflink Track":
            return True
        if last_attempt:
            print(machine.succeed("cat /run/nginx/updates.log"))
            raise AssertionError(f"Jellyfin still shows {title!r} after Lidarr retagged {track}")
        return False

    with subtest("Jellyfin picks up the new title without a manual scan"):
        retry(title_updated, timeout=timedelta(seconds=30))
