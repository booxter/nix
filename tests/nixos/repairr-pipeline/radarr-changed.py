# ruff: noqa: F821
machine.start()
with subtest("another import changes the library file while a repair is paused"):
    job = plan_with_repairs_paused(machine)
    machine.succeed(f"touch {FIXTURE}/changed", f"rm {PAUSE}")
    wait_for_json(machine, job, '.state == "blocked" and .reasonCode == "evidence_changed"')
    assert submitted_imports(machine) == []
