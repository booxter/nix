# ruff: noqa: F821
# The test driver and lib/jellyfin.py supply machine, api, json and shlex.
from datetime import timedelta


def library_scan():
    return next(task for task in api("ScheduledTasks") if task["Key"] == "RefreshLibrary")


def scan():
    previous = library_scan().get("LastExecutionResult")
    api("Library/Refresh", method="POST")

    def finished(_):
        task = library_scan()
        result = task.get("LastExecutionResult")
        if task["State"] != "Idle" or not result or result == previous:
            return False
        assert result["Status"] == "Completed", result
        return True

    retry(finished, timeout=timedelta(seconds=90))


def tracks():
    result = api("Items?Recursive=true&IncludeItemTypes=Audio&Fields=Path")
    return [item["Path"] for item in result["Items"]]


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


machine.start()
machine.wait_for_unit("nginx.service")
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
token = ""
user = api("Startup/FirstUser")
api("Startup/Complete", method="POST")
token = api("Users/AuthenticateByName", method="POST", data={"Username": user["Name"]})[
    "AccessToken"
]

with subtest("Only a notification can discover a new track"):
    config = api("System/Configuration")
    config["LibraryMonitorDelay"] = 3
    api("System/Configuration", method="POST", data=config)
    api(f"ScheduledTasks/{library_scan()['Id']}/Triggers", method="POST", data=[])
    api(
        "Library/VirtualFolders?name=Music&collectionType=music&refreshLibrary=false",
        method="POST",
        data={
            "LibraryOptions": {
                "PathInfos": [{"Path": "/mnt/media/library/music"}],
                "EnableRealtimeMonitor": False,
            }
        },
    )
    scan()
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


def discovered(last_attempt):
    if destination in tracks():
        return True
    if not last_attempt:
        return False

    print(machine.succeed("cat /run/nginx/updates.log"))
    scan()
    assert destination in tracks(), "Jellyfin could not read the track even after a full scan"
    raise AssertionError(f"Only a manual Jellyfin scan discovered {destination}")


with subtest("Jellyfin discovers the imported track without a manual scan"):
    retry(discovered, timeout=timedelta(seconds=30))
