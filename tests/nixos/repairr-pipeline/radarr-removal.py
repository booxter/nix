# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("a same-size replacement blocks the saved plan before Radarr receives a command"):
    machine.start()
    job = plan_with_repairs_paused(machine)
    original_case = read_job(machine, job)
    assert original_case["actions"]["remove"], original_case
    # A new inode with identical bytes and timestamps isolates the identity change.
    replacement = replace_file(machine, VIDEO)
    machine.succeed(f"rm {PAUSE}")
    wait_for_json(machine, job, '.state == "blocked" and .reasonCode == "evidence_changed"')
    assert submitted_imports(machine) == []
    assert machine.succeed(f"stat -c '%i %s %Y' {VIDEO}").split() == replacement

with subtest("a removal confirmation belongs to the file the operator reviewed"):
    # Restart to observe the replacement immediately. Use the new CSRF credentials
    # for both requests so only the case fingerprint distinguishes them.
    machine.succeed(f"touch {PAUSE}", "systemctl restart repairr.service")
    wait_for_json(machine, job, '.state == "ready"')
    current_case = read_job(machine, job)
    assert current_case["actions"]["remove"], current_case
    assert original_case["revision"] == current_case["revision"]
    assert original_case["fingerprint"] != current_case["fingerprint"]
    token = current_case["csrfToken"]
    assert current_case["blocklist"] is True
    keep_release = {"id": COMPLETED_QUEUE_ID, "blocklist": False}
    block_release = {"id": COMPLETED_QUEUE_ID, "blocklist": True}

    assert machine.succeed(action_request(job + "/remove", token, original_case)) == "409"
    queue = "curl -fsS http://127.0.0.1:7878/api/v3/queue"
    assert COMPLETED_QUEUE_ID in [
        row["id"] for row in json.loads(machine.succeed(queue))["records"]
    ]

with subtest("temporary queue absence cannot complete an operator removal"):
    machine.succeed(f"touch {FIXTURE}/queue-hidden")
    assert (
        machine.succeed(action_request(job + "/remove", token, current_case, blocklist=False))
        == "204"
    )
    pending = wait_for_json(machine, job, '.state == "blocked" and .pendingAction == "delete"')
    assert submitted_removals(machine) == []

    machine.succeed("systemctl restart repairr.service")
    assert find_job(machine, "radarr", "Example Movie", state="blocked", view="history") == job
    assert read_job(machine, job)["pendingAction"] == "delete"
    assert submitted_removals(machine) == []

    machine.succeed(
        f"touch {FIXTURE}/reject-removal",
        f"rm {FIXTURE}/queue-hidden",
        "systemctl restart repairr.service",
        shlex.join(["date", "-s", pending["retryAt"]]),
    )
    wait_for_json(machine, job, '.state == "blocked" and (.reason | contains("409"))')
    assert submitted_removals(machine) == [keep_release]

with subtest("a failed removal cannot delete a replacement on retry"):
    # Restart to observe the replacement before the retry. The latest case
    # now differs from the approval saved alongside the failed request.
    machine.succeed("systemctl stop repairr.service")
    replacement = replace_file(machine, VIDEO)
    machine.succeed("systemctl start repairr.service")
    changed = wait_for_json(
        machine, job, f".fingerprint != {json.dumps(current_case['fingerprint'])}"
    )
    assert changed["pendingAction"] == "delete", changed
    machine.succeed(f"rm {FIXTURE}/reject-removal", shlex.join(["date", "-s", changed["retryAt"]]))
    assert find_job(machine, "radarr", "Example Movie", view="inbox") == job
    assert submitted_removals(machine) == [keep_release]
    assert machine.succeed(f"stat -c '%i %s %Y' {VIDEO}").split() == replacement
    assert COMPLETED_QUEUE_ID in [
        row["id"] for row in json.loads(machine.succeed(queue))["records"]
    ]

    fresh = read_job(machine, job)
    assert fresh["pendingAction"] == "confirm_removal", fresh
    assert fresh["blocklist"] is False
    assert "retryAt" not in fresh, fresh
    assert fresh["fingerprint"] != current_case["fingerprint"]

with subtest("a lost DELETE reply stays unconfirmed while the queue row is absent"):
    machine.succeed(f"touch {FIXTURE}/drop-removal-reply")
    assert (
        machine.succeed(action_request(job + "/remove", fresh["csrfToken"], fresh, blocklist=True))
        == "204"
    )
    pending = wait_for_json(machine, job, '.state == "blocked" and .pendingAction == "delete"')
    assert submitted_removals(machine) == [keep_release, block_release]

    machine.succeed("systemctl restart repairr.service")
    assert find_job(machine, "radarr", "Example Movie", state="blocked", view="history") == job
    machine.succeed(shlex.join(["date", "-s", pending["retryAt"]]))
    pending = wait_for_json(
        machine,
        job,
        '.state == "blocked" and .pendingAction == "delete" '
        f"and .retryAt != {json.dumps(pending['retryAt'])}",
    )
    assert submitted_removals(machine) == [keep_release, block_release]

with subtest("a DELETE acknowledgement survives a confirmation outage and restart"):
    machine.succeed(
        f"rm {FIXTURE}/removed {FIXTURE}/drop-removal-reply",
        f"touch {FIXTURE}/fail-removal-confirmation",
        "systemctl restart repairr.service",
        shlex.join(["date", "-s", pending["retryAt"]]),
    )
    pending = wait_for_json(
        machine,
        job,
        '.state == "blocked" and .pendingAction == "delete" and (.reason | contains("503"))',
    )
    assert submitted_removals(machine) == [keep_release, block_release, block_release]
    machine.succeed("systemctl restart repairr.service")
    wait_for_json(machine, job, '.state == "blocked" and .pendingAction == "delete"')

    machine.succeed(
        f"rm {FIXTURE}/queue-unavailable",
        f"touch {FIXTURE}/blocked",
        shlex.join(["date", "-s", pending["retryAt"]]),
    )
    assert find_job(machine, "radarr", "Example Movie", state="removed", view="history") == job
    assert submitted_removals(machine) == [keep_release, block_release, block_release]
    assert [row["id"] for row in json.loads(machine.succeed(queue))["records"]] == [
        UNFINISHED_QUEUE_ID
    ]

with subtest("Radarr reconciles missing downloads across restarts"):
    machine.succeed(
        f"rm {FIXTURE}/removed {FIXTURE}/blocked",
        "systemctl restart repairr.service",
    )
    check_removal_recovery(machine, "radarr", "Example Movie", job)
    assert submitted_removals(machine) == [keep_release, block_release, block_release]
