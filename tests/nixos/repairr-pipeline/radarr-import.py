# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
machine.start()
machine.wait_for_open_port(7878)
reports = collect_queue(machine)

with subtest("the planner can select the completed movie for manual import"):
    case = reports[COMPLETED_QUEUE_ID]["case"]
    movie = case["radarr"]["movie"]
    assert movie["title"] == "Example Movie", movie
    assert movie["radarr_id"] == 42 and movie["tmdb_id"] == 123456, movie

    (video,) = case["files"]
    assert_fixture_video(video)
    # The offered import must refer to the same file the helper inspected.
    offered_files = {
        option["file_id"]
        for option in case["capabilities"]
        if option["action"] == "manual_import_file_v1"
    }
    assert video["file_id"] in offered_files, case["capabilities"]

with subtest("the planner case keeps the local path and download-client ID private"):
    planner_input = json.dumps(reports[COMPLETED_QUEUE_ID]["case"])
    assert "/var/lib/repairr-pipeline" not in planner_input
    assert "SABnzbd_nzo_complete" not in planner_input

with subtest("the unfinished download reports problems from both Radarr and SABnzbd"):
    job = plan_with_repairs_paused(machine)
    unfinished = reports[UNFINISHED_QUEUE_ID]
    # Radarr still lists the download as active, and SABnzbd has no history for it.
    expected = {"incomplete_download", "unsupported_queue_state", "download_not_found"}
    assert set(unfinished["findings"]) == expected, unfinished
    assert "case" not in unfinished, unfinished
    unfinished_job = read_job(machine, find_job(machine, "radarr", "Unfinished Movie"))
    assert set(unfinished_job["findings"]) == expected, unfinished_job
    assert unfinished_job["fingerprint"] == "" and unfinished_job["attempts"] == [], unfinished_job

with subtest("Radarr preserves its retry while the queue item disappears across restart"):
    import_attempt = retry_after_queue_outage(machine, job, "radarr")

with subtest("the selected file is confirmed only when Radarr reports a new import"):
    # The command received by Radarr shows exactly what passed authorization.
    (command,) = submitted_imports(machine)
    assert command["name"] == "ManualImport" and command["importMode"] == "copy", command
    (selected,) = command["files"]
    assert (selected["path"], selected["movieId"], selected["downloadId"]) == (
        VIDEO,
        42,
        "SABnzbd_nzo_complete",
    ), selected
    machine.wait_until_succeeds(f"test -e {FIXTURE}/history-checked")
    assert read_job(machine, job)["attempts"][-1]["state"] == "importing"

with subtest("a fresh poll finds a new movie while the first waits for import history"):
    # Restart to poll immediately. Radarr still lists the first movie, but
    # its source has gone away and only import history can confirm it now.
    machine.succeed(
        "systemctl stop repairr.service", f"rm {VIDEO}", "systemctl start repairr.service"
    )
    new_movie = find_job(machine, "radarr", "New Movie")
    assert read_job(machine, new_movie)["reasonCode"] == "incomplete_download"
    detail = read_job(machine, job)
    assert detail["attempts"][-1]["state"] == "importing" and "inspectionError" not in detail, (
        detail
    )
    confirm_from_history(machine, job, attempt_number=import_attempt)
