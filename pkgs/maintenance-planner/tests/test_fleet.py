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
                "every": {"weeks": 1},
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
    starts = sorted(minutes(host["backup"].calendar) for host in schedule.values())
    assert len(starts) == 20
    assert all(b - a >= 15 for a, b in pairwise(starts))
    assert solve(fleet) == schedule


def test_parallel_uploads_between_storage_recovery_and_sunday_pruning() -> None:
    daily = {"window": "night", "durationMinutes": 10}
    backup = daily | {"resources": {"hosts": {"storage": "shared"}}}
    storage = {
        "reboot": {
            "window": "early",
            "durationMinutes": 5,
            "recoveryMinutes": 5,
            "resources": {"hosts": {"storage": "exclusive"}},
        },
    }
    for client in ("a", "b"):
        storage[f"upload-{client}"] = daily | {"after": [f"{client}.backup"]}
        storage[f"prune-{client}"] = {
            "window": "sunday",
            "every": {"weeks": 1},
            "durationMinutes": 10,
            "after": [f"upload-{client}"],
        }

    fleet = Fleet.model_validate(
        {
            "windows": {
                "early": {"start": "04:00", "end": "04:10"},
                "night": {"start": "04:00", "end": "04:30"},
                "sunday": {"start": "04:00", "end": "04:40", "weekdays": ["Sun"]},
            },
            "hosts": {"storage": storage, "a": {"backup": backup}, "b": {"backup": backup}},
        }
    )
    schedule = solve(fleet)
    for client in ("a", "b"):
        assert schedule[client]["backup"].calendar == "04:10"
        assert schedule["storage"][f"upload-{client}"].calendar == "04:20"
        assert schedule["storage"][f"prune-{client}"].calendar == "Sun 04:30"
