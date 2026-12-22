from itertools import pairwise

from maintenance_planner.models import Fleet, minutes
from maintenance_planner.solver import solve


def example_fleet() -> Fleet:
    base = {"window": "night", "durationMinutes": 15}
    hosts = {}
    for index in range(20):
        name = f"node{index}"
        exclusive = {name: "exclusive"}
        hosts[name] = {
            "upgrade": base | {"durationMinutes": 30, "resources": {"hosts": exclusive}},
            "reboot": base
            | {
                "cadence": "weekly",
                "resources": {"hosts": exclusive, "groups": {"cluster": "exclusive"}},
            },
            "dump": base,
            "backup": base | {"after": ["dump"], "resources": {"hosts": {"node0": "shared"}}},
            "refresh": base,
        }
    return Fleet.model_validate(
        {
            "windows": {"night": {"start": "00:00", "end": "07:00"}},
            "hosts": hosts,
        }
    )


def test_hundred_jobs_share_a_backup_destination() -> None:
    fleet = example_fleet()
    schedule = solve(fleet)
    starts = sorted(minutes(host["backup"]) for host in schedule.values())
    assert len(starts) == 20
    assert all(b - a >= 15 for a, b in pairwise(starts))
    assert solve(fleet) == schedule
