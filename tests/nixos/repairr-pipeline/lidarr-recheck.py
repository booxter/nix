# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("only the surviving row of a shared download stays active"):
    machine.start()
    machine.wait_for_open_port(7878)
    machine.succeed("touch /run/lidarr-fixture/shared-download")
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    earlier = f"{REPAIRR}/api/jobs?service=lidarr&q=Earlier&view="
    blocked = wait_for_json(machine, earlier + "inbox", "length == 3")
    machine.succeed("rm /run/lidarr-fixture/shared-download", "systemctl restart repairr.service")
    history = wait_for_json(machine, earlier + "history", "length == 3")
    assert {row["id"] for row in history} == {row["id"] for row in blocked}
    assert read_job(machine, earlier + "inbox") == []
    assert find_job(machine, "lidarr", "Example Album", view="activity") == job

with subtest("an album that resumes downloading blocks the saved plan before import"):
    machine.succeed("touch /run/lidarr-fixture/downloading", "rm /run/pause-lidarr-repairs")

    detail = wait_for_json(
        machine, job, '.state == "blocked" and .reasonCode == "incomplete_download"'
    )
    assert detail["attempts"][0]["state"] == "blocked", detail
    assert submitted_imports(machine) == []

with subtest("a completed library album is declined without an operator question"):
    # A fresh poll records what is currently preventing inspection.
    machine.succeed("systemctl restart repairr.service")
    wait_for_json(machine, job, '.findings == ["incomplete_download", "unstable_download"]')

    machine.succeed(
        "systemctl stop repairr.service",
        "rm /run/lidarr-fixture/downloading",
        "touch /run/lidarr-fixture/library-complete",
        "systemctl start repairr.service",
    )
    declined = wait_for_json(machine, job, '.reasonCode == "no_repair_needed"')
    assert_planner_stop(declined, "no_repair_needed", "There are no missing tracks to import.")
    assert "findings" not in declined and "inspectionError" not in declined, declined
    assert not declined["actions"]["answer"] and "question" not in declined, declined
    inbox = read_job(machine, f"{REPAIRR}/api/jobs?service=lidarr&view=inbox")
    assert inbox == [], inbox
    assert submitted_imports(machine) == []

with subtest("Lidarr rechecks the download even when the prepared tracks have identical bytes"):
    reviewed = read_job(machine, job)
    track = "/var/lib/repairr-pipeline/Example.Album/01.flac"
    replacement = replace_file(machine, track)
    assert (
        machine.succeed(action_request(job + "/remove", reviewed["csrfToken"], reviewed)) == "204"
    )
    assert find_job(machine, "lidarr", "Example Album", view="inbox") == job
    fresh = read_job(machine, job)
    assert (
        fresh["pendingAction"] == "confirm_removal"
        and fresh["fingerprint"] != reviewed["fingerprint"]
    )
    assert machine.succeed(f"stat -c '%i %s %Y' {track}").split() == replacement
