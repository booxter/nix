# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("Lidarr reconciles missing downloads across restarts"):
    machine.start()
    job = plan_with_repairs_paused(machine, "lidarr", "Example Album")
    check_removal_recovery(machine, "lidarr", "Example Album", job)
