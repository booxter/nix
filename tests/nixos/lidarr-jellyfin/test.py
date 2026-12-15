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
    provider.update(name="Jellyfin", onReleaseImport=True)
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


with subtest("Only a notification can discover a new track"):
    machine.wait_for_unit("nginx.service")
    setup_music_library("/mnt/media/library/music")
    assert not tracks()
    connect_lidarr()

with subtest("Lidarr imports a new release"):
    machine.succeed(
        "ffmpeg -v error -f lavfi -i anoisesrc=r=44100:seed=1 "
        "-t 10 -sample_fmt s16 -c:a flac '/mnt/media/torrents/lidarr/Reflink Track.flac'"
    )
    # Lidarr uses replaceExistingFiles to classify the import as a new download.
    destination = machine.succeed(
        "cd /etc && python3 -c 'from arr_import import import_track; "
        "print(import_track(hardlinks=False, replace_existing=True))'",
        timeout=240,
    ).strip()

with subtest("Jellyfin discovers the imported track without a manual scan"):
    try:
        wait_for_track(destination)
    except AssertionError:
        print(machine.succeed("cat /run/nginx/updates.log"))
        raise
