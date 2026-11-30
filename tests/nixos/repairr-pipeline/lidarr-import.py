# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
from pathlib import PurePosixPath

with subtest("Lidarr recovers staged tracks after source cleanup and queue outages"):
    machine.start()
    machine.succeed("touch /run/capture-album-artifacts.json")
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    artifacts = json.loads(machine.succeed("cat /run/capture-album-artifacts.json"))
    expected_tags = {
        "01.oga": ("First track", "Example Artist", 1),
        "02.flac": ("Second track", "Guest Artist", 2),
    }
    assert len(artifacts) == len(expected_tags), artifacts
    for artifact in artifacts:
        name = PurePosixPath(artifact["relative_path"]).name
        tags = {tag["name"]: tag["value"] for tag in artifact["tags"]}
        assert (tags["title"], tags["artist"], int(tags["track"])) == expected_tags[name], tags
        checksum = machine.succeed(
            f"tar -xzOf /var/lib/repairr-pipeline/Example.Album/release.tar.gz {name} | sha256sum"
        ).split()[0]
        assert artifact["fingerprint"] == f"sha256:{checksum}", artifact
    machine.succeed(
        "rm -r /var/lib/repairr-pipeline/Example.Album",
        "touch /run/lidarr-fixture/download-expired",
    )
    import_attempt = retry_after_queue_outage(machine, job, "lidarr")

with subtest("Lidarr confirms the album only after both selected tracks appear in history"):
    # The fixture returns a completed command and history for just 01.oga.
    # Wait for Repairr to record that it checked both before releasing 02.flac.
    machine.wait_until_succeeds("test -e /run/lidarr-fixture/command-checked")
    detail = read_job(machine, job)
    assert (
        detail["attempts"][-1]["state"] == "importing" and "receipt" not in detail["attempts"][-1]
    )
    machine.succeed("touch /run/lidarr-fixture/publish-second-track")
    files = confirmed_files(machine, job, attempt_number=import_attempt)

    (command,) = submitted_imports(machine)
    assert command["name"] == "ManualImport" and command["importMode"] == "copy", command
    expected = {"01.oga": 12, "02.flac": 11}
    assert len(command["files"]) == len(expected), command
    selected_paths = {}
    for file in command["files"]:
        path = PurePosixPath(file["path"])
        assert path.is_relative_to("/var/lib/repairr-pipeline/.media-repair/workspaces"), file
        assert "release.tar.gz" in path.parts, file
        assert (file["artistId"], file["albumId"], file["albumReleaseId"]) == (7, 3, 81), file
        (track_id,) = file["trackIds"]
        assert track_id == expected[path.name], file
        selected_paths[track_id] = str(path)
    assert set(selected_paths) == set(expected.values()), command
    assert len(files) == 2 and {f["trackId"]: f["droppedPath"] for f in files} == selected_paths, (
        files
    )
