# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("Lidarr confirms both tracks after its command response is lost and Repairr restarts"):
    machine.start()
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    restart_after_lost_reply(machine, job, "lidarr")

    # Only the first track was in history during the restart.
    machine.succeed("touch /run/lidarr-fixture/publish-second-track")
    files = confirmed_files(machine, job)
    assert sorted((file["trackId"], file["historyId"]) for file in files) == [(11, 92), (12, 91)], (
        files
    )
    assert len(submitted_imports(machine)) == 1
