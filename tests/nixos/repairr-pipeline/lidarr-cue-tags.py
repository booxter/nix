# ruff: noqa: F821
with subtest("Split tracks carry cue tags through planning and import"):
    machine.start()
    machine.succeed("touch /run/capture-album-artifacts.json")
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    artifacts = json.loads(machine.succeed("cat /run/capture-album-artifacts.json"))
    machine.succeed(
        "touch /run/lidarr-fixture/publish-second-track", "rm /run/pause-lidarr-repairs"
    )
    assert len(confirmed_files(machine, job)) == 2

    by_name = {file["relative_path"]: file for file in artifacts}
    assert set(by_name) == {"01.flac", "02.flac"}, artifacts
    for number, title, artist in [
        (1, "First track", "Example Artist"),
        (2, "Second track", "Guest Artist"),
    ]:
        name = f"{number:02}.flac"
        planned = {tag["name"]: tag["value"] for tag in by_name[name]["tags"]}
        probe = machine.succeed(
            "ffprobe -v error -of json -show_entries format_tags "
            f"/run/lidarr-fixture/library/{name}"
        )
        embedded = {
            key.lower(): value for key, value in json.loads(probe)["format"]["tags"].items()
        }
        for tags in (planned, embedded):
            assert (tags["title"], tags["artist"], int(tags["track"])) == (title, artist, number), (
                tags
            )
