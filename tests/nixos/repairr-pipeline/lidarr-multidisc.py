# ruff: noqa: F821
with subtest("Each image supplies the tracks for its own numbered disc"):
    machine.start()
    machine.succeed("touch /run/capture-album-artifacts.json")
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    artifacts = json.loads(machine.succeed("cat /run/capture-album-artifacts.json"))
    by_path = {artifact["relative_path"]: artifact for artifact in artifacts}
    machine.succeed(
        "touch /run/lidarr-fixture/publish-second-track", "rm /run/pause-lidarr-repairs"
    )
    assert len(confirmed_files(machine, job)) == len(by_path) == 4
    for disc in (1, 2):
        for track in (1, 2):
            name = f"disc {disc}/{track:02}.flac"
            artifact = by_path[name]
            planned = {tag["name"]: tag["value"] for tag in artifact["tags"]}
            output = machine.succeed(
                "ffprobe -v error -of json -show_entries format=duration:format_tags "
                f"'/run/lidarr-fixture/library/{name}'"
            )
            media = json.loads(output)["format"]
            embedded = {key.lower(): value for key, value in media["tags"].items()}
            for tags in (planned, embedded):
                assert (int(tags["disc"]), int(tags["track"])) == (disc, track), tags
            assert float(media["duration"]) == (1 if track == 1 else disc), media
