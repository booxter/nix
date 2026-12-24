# ruff: noqa: F821
machine.start()
with subtest("only the MP3 track of a mixed-quality album is upgraded to FLAC"):
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    detail = read_job(machine, job)
    assert "Track 2: FLAC 24bit → FLAC: lower quality" in detail["comparisons"], detail
    machine.succeed("rm /run/pause-lidarr-repairs")
    (receipt,) = confirmed_files(machine, job)
    assert (receipt["trackId"], receipt["trackFileId"]) == (12, 112), receipt
    (command,) = submitted_imports(machine)
    assert not command.get("replaceExistingFiles"), command
    (file,) = command["files"]
    assert file["trackIds"] == [12] and file["disableReleaseSwitching"], file
