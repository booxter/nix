# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
from pathlib import PurePosixPath

with subtest(
    "Radarr imports its verified workspace after source cleanup and expired client history"
):
    machine.start()
    job = plan_with_repairs_paused(machine)
    machine.succeed(
        "systemctl stop repairr.service",
        f"rm -r {PurePosixPath(VIDEO).parent}",
        f"touch {FIXTURE}/download-expired",
        "systemctl start repairr.service",
        f"rm {PAUSE}",
    )
    wait_for_json(machine, job, '.state == "importing"')
    (command,) = submitted_imports(machine)
    (selected,) = command["files"]
    staged = PurePosixPath(selected["path"])
    assert staged.is_relative_to("/var/lib/repairr-pipeline/.media-repair/workspaces"), staged
    confirm_from_history(machine, job, expected_path=str(staged))
