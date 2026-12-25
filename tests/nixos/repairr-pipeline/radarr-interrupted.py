# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("an interrupted preparation retries automatically before any submission"):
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
    wait_for_json(
        machine, job, '.state == "importing" and .attempts[0].reasonCode == "interrupted"'
    )
    confirm_from_history(machine, job, attempt_number=2)
