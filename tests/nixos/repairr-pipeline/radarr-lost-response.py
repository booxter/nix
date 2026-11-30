# ruff: noqa: F821
# The test driver supplies machine and subtest; Nix prepends helpers.py.
with subtest("Radarr confirms the movie after its command response is lost and Repairr restarts"):
    machine.start()
    job = plan_with_repairs_paused(machine)
    restart_after_lost_reply(machine, job, "radarr")
    confirm_from_history(machine, job)
