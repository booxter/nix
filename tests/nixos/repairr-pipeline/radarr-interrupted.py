# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.


def interrupt_preparation(job):
    # Stop the queue response during authorization, before any import request.
    machine.succeed("systemctl kill -s STOP repairr-fixture.service", f"rm {PAUSE}")
    wait_for_json(machine, job, '.state == "running"')
    machine.succeed("systemctl kill -s KILL repairr.service")
    machine.wait_until_succeeds("systemctl is-failed repairr.service")
    machine.succeed(
        f"touch {PAUSE}",
        "systemctl kill -s CONT repairr-fixture.service",
        "systemctl start repairr.service",
    )


with subtest("three automatic retries survive daemon restarts"):
    machine.start()
    job = plan_with_repairs_paused(machine)
    for number in range(1, 4):
        interrupt_preparation(job)
        ready = wait_for_json(machine, job, '.state == "ready"')
        assert len(ready["attempts"]) == number and "question" not in ready, ready
        assert ready["attempts"][-1]["reasonCode"] == "interrupted", ready

with subtest("after the third retry an operator can resume without duplicate imports"):
    interrupt_preparation(job)
    reviewed = reopen_execution_question(machine, job, "retry")
    answer = action_request(job + "/answer", reviewed["csrfToken"], reviewed)
    assert machine.succeed(answer) == "204"
    machine.succeed(f"rm {PAUSE}")
    confirm_from_history(machine, job, attempt_number=5)
