# ruff: noqa: F821
machine.start()
with subtest("an unparseable movie adds verified preferred audio at the same quality"):
    job = plan_with_repairs_paused(machine)
    machine.succeed(f"rm {PAUSE}")
    wait_for_json(machine, job, '.state == "importing" and .attempts[-1].commandId == 1')
    (command,) = submitted_imports(machine)
    (file,) = command["files"]
    assert {language["id"] for language in file["languages"]} == {1, 11}, command

with subtest("history cannot confirm a replacement while the catalog still has the old file"):
    machine.succeed(
        "systemctl stop repairr.service",
        f"rm -f {FIXTURE}/history-checked",
        f"touch {FIXTURE}/publish-import",
        "systemctl start repairr.service",
    )
    machine.wait_for_open_port(8790)
    machine.wait_until_succeeds(f"test -e {FIXTURE}/history-checked")
    assert read_job(machine, job)["state"] == "importing"
    machine.succeed(f"touch {FIXTURE}/catalog-updated")
    confirm_from_history(machine, job)
