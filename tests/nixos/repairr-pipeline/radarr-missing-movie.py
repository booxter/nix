# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("the scan and pre-import recheck both report a missing movie"):
    machine.start()
    job = plan_with_repairs_paused(machine)
    machine.succeed(f"touch {FIXTURE}/missing-movie")
    report = collect_queue(machine)[COMPLETED_QUEUE_ID]
    assert report["findings"] == ["missing_movie_id"] and "case" not in report, report

    machine.succeed(f"rm {PAUSE}")
    blocked = wait_for_json(machine, job, '.state == "blocked"')
    assert blocked["reason"] == "missing_movie_id", blocked
    assert submitted_imports(machine) == []
