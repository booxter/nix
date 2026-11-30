# ruff: noqa: F821
album = "/var/lib/repairr-pipeline/Example.Album"
with subtest("A single image still needs a usable cue"):
    machine.start()
    machine.wait_for_open_port(7878)
    machine.succeed(
        f"mv {album}/02.flac /run/02.flac",
        "touch /run/pause-lidarr-repairs",
        "systemctl start repairr.service",
    )
    job = find_job(machine, "lidarr", "Example Album")
    wait_for_json(machine, job, '.reasonCode == "invalid_cue_sheet"')
    assert submitted_imports(machine) == []

with subtest("Split tracks reach Lidarr with only their own metadata"):
    machine.succeed(
        "systemctl stop repairr.service",
        f"mv /run/02.flac {album}/02.flac",
        "touch /run/capture-album-artifacts.json",
    )
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    artifacts = json.loads(machine.succeed("cat /run/capture-album-artifacts.json"))
    tags = {
        file["relative_path"]: {tag["name"]: tag["value"] for tag in file["tags"]}
        for file in artifacts
    }
    assert set(tags) == {"01.flac", "02.flac"}, artifacts
    assert "title" not in tags["01.flac"] and tags["02.flac"]["title"] == "Second track", tags
    assert all("artist" not in values for values in tags.values()), tags
    machine.succeed(
        "touch /run/lidarr-fixture/publish-second-track", "rm /run/pause-lidarr-repairs"
    )
    assert {file["trackId"] for file in confirmed_files(machine, job)} == {11, 12}
    for name in tags:
        machine.succeed(f"cmp {album}/{name} /run/lidarr-fixture/library/{name}")
