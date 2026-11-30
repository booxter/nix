# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("an interrupted preparation waits for the operator before it tries again"):
    machine.start()
    job = plan_with_repairs_paused(machine)
    # Hold Radarr's reply to the authorization check so the daemon dies before submission.
    machine.succeed("systemctl kill -s STOP repairr-fixture.service", f"rm {PAUSE}")
    wait_for_json(machine, job, '.state == "running"')
    machine.succeed("systemctl kill -s KILL repairr.service")
    machine.wait_until_succeeds("systemctl is-failed repairr.service")
    machine.succeed(
        "systemctl kill -s CONT repairr-fixture.service",
        "systemctl start repairr.service",
    )
    reviewed = reopen_execution_question(machine, job, "retry")
    answer = action_request(job + "/answer", reviewed["csrfToken"], reviewed)
    assert machine.succeed(answer) == "204"
    confirm_from_history(machine, job, attempt_number=2)
