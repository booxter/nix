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


machine.start()
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
token = ""
user = api("Startup/FirstUser")
api("Startup/Complete", method="POST")
token = api("Users/AuthenticateByName", method="POST", data={"Username": user["Name"]})[
    "AccessToken"
]


def setup_music_library(root):
    config = api("System/Configuration")
    config["LibraryMonitorDelay"] = 3
    api("System/Configuration", method="POST", data=config)
    api(f"ScheduledTasks/{library_scan()['Id']}/Triggers", method="POST", data=[])
    api(
        "Library/VirtualFolders?name=Music&collectionType=music&refreshLibrary=false",
        method="POST",
        data={
            "LibraryOptions": {
                "PathInfos": [{"Path": root}],
                "EnableRealtimeMonitor": False,
            }
        },
    )
    scan()


def wait_for_track(path):
    def discovered(last_attempt):
        if path in tracks():
            return True
        if not last_attempt:
            return False

        scan()
        assert path in tracks(), "Jellyfin could not read the track even after a full scan"
        raise AssertionError(f"Only a manual Jellyfin scan discovered {path}")

    retry(discovered, timeout=timedelta(seconds=30))
