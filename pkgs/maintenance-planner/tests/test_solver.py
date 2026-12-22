import pytest
from maintenance_planner.models import Fleet
from maintenance_planner.solver import Infeasible, solve


def test_allocate_constrained_job_before_flexible_job() -> None:
    fleet = Fleet.model_validate(
        {
            "windows": {
                "early": {"start": "03:00", "end": "03:30"},
                "full": {"start": "03:00", "end": "04:00"},
            },
            "hosts": {
                "a": {
                    "copy": {
                        "window": "full",
                        "durationMinutes": 30,
                        "resources": {"hosts": {"b": "shared"}},
                    }
                },
                "b": {
                    "reboot": {
                        "window": "early",
                        "durationMinutes": 30,
                        "resources": {"hosts": {"b": "exclusive"}},
                    }
                },
            },
        }
    )
    assert solve(fleet) == {"a": {"copy": "03:30"}, "b": {"reboot": "03:00"}}


def test_chain_with_multiple_predecessors() -> None:
    job = {"window": "night", "durationMinutes": 10}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "23:50", "end": "00:20"}},
            "hosts": {
                "a": {"dump": job, "backup": job | {"after": ["dump", "b.dump"]}},
                "b": {"dump": job, "offload": job | {"after": ["a.backup"]}},
            },
        }
    )
    assert solve(fleet) == {
        "a": {"dump": "23:50", "backup": "00:00"},
        "b": {"dump": "23:50", "offload": "00:10"},
    }


def test_impossible_dependency() -> None:
    job = {"window": "night", "durationMinutes": 11}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "01:00", "end": "01:20"}},
            "hosts": {"a": {"dump": job, "backup": job | {"after": ["dump"]}}},
        }
    )
    with pytest.raises(Infeasible, match=r"a.backup after a.dump"):
        solve(fleet)


def test_weekly_group_uses_both_weekend_days() -> None:
    job = {
        "window": "weekend",
        "durationMinutes": 30,
        "cadence": "weekly",
        "resources": {"groups": {"builders": "exclusive"}},
    }
    fleet = Fleet.model_validate(
        {
            "windows": {"weekend": {"start": "02:00", "end": "02:30", "weekdays": ["Sat", "Sun"]}},
            "hosts": {host: {"upgrade": job} for host in ("a", "b")},
        }
    )
    assert {jobs["upgrade"] for jobs in solve(fleet).values()} == {"Sat 02:00", "Sun 02:00"}


@pytest.mark.parametrize("cadence", ["daily", "weekly"])
def test_sunday_spill_blocks_monday(cadence: str) -> None:
    fleet = Fleet.model_validate(
        {
            "windows": {
                "late": {"start": "23:50", "end": "00:20", "weekdays": ["Sun"]},
                "early": {
                    "start": "00:10",
                    "end": "00:20",
                    **({"weekdays": ["Mon"]} if cadence == "weekly" else {}),
                },
            },
            "hosts": {
                "a": {
                    "copy": {"window": "late", "durationMinutes": 30, "cadence": "weekly"},
                    "reboot": {
                        "window": "early",
                        "durationMinutes": 10,
                        "cadence": cadence,
                        "resources": {"hosts": {"a": "exclusive"}},
                    },
                }
            },
        }
    )
    with pytest.raises(Infeasible, match="host:a"):
        solve(fleet)
