# ruff: noqa: F821
with subtest("Lidarr imports the whole recording described by a one-track cue"):
    machine.start()
    machine.succeed("touch /run/capture-album-artifacts.json")
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    (artifact,) = json.loads(machine.succeed("cat /run/capture-album-artifacts.json"))
    assert {"name": "title", "value": "First track"} in artifact["tags"], artifact
    machine.succeed("rm /run/pause-lidarr-repairs")
    (recording,) = confirmed_files(machine, job)
    assert recording["trackId"] == 12, recording
    machine.succeed(
        "cmp '/var/lib/repairr-pipeline/Example.Album/Complete performance.flac' "
        "'/run/lidarr-fixture/library/Complete performance.flac'"
    )
