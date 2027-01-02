import pytest
from maintenance_planner.cli import plan
from maintenance_planner.models import Fleet, Start
from maintenance_planner.solver import Infeasible, solve


def test_keep_slots_through_addition_removal_and_window_changes() -> None:
    job = {"window": "night", "durationMinutes": 15}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "02:00", "end": "02:15"}},
            "hosts": {"a": {"backup": job}},
        }
    )
    original = plan(fleet, {})
    fleet.windows["night"].start = "01:00"
    fleet.windows["night"].end = "03:00"
    fleet.hosts["a"]["scan"] = fleet.hosts["a"]["backup"]
    added = plan(fleet, original)
    assert added["a"]["backup"] == original["a"]["backup"]
    assert plan(fleet, added) == added

    del fleet.hosts["a"]["scan"]
    assert plan(fleet, added) == original
    fleet.windows["night"].start = "02:45"
    assert plan(fleet, original)["a"]["backup"].start.calendar == "02:45"


def test_exclusive_job_moves_only_the_conflicting_slot() -> None:
    job = {"window": "night", "durationMinutes": 15}
    fleet = Fleet.model_validate(
        {
            "windows": {
                "night": {"start": "01:00", "end": "02:00"},
                "early": {"start": "01:00", "end": "01:15"},
            },
            "hosts": {"a": {"copy": job, "scan": job}},
        }
    )
    original = plan(fleet, {})
    fleet.windows["night"].end = "03:00"
    fleet.hosts["a"]["upgrade"] = fleet.hosts["a"]["copy"].model_copy(deep=True)
    upgrade = fleet.hosts["a"]["upgrade"]
    upgrade.window = "early"
    upgrade.resources.hosts["a"] = "exclusive"

    updated = plan(fleet, original)
    for name, slot in original["a"].items():
        assert (updated["a"][name] != slot) == (slot.start.calendar == "01:00")
    assert plan(fleet, updated) == updated


def test_earliest_start_of_most_constrained_job_blocks_both_others() -> None:
    exclusive = {"hosts": {"a": "exclusive"}}
    fleet = Fleet.model_validate(
        {
            "windows": {
                "middle": {"start": "00:01", "end": "00:03"},
                "full": {"start": "00:00", "end": "00:04"},
                "late": {"start": "00:01", "end": "00:04"},
            },
            "hosts": {
                "a": {
                    "one": {"window": "middle", "durationMinutes": 1, "resources": exclusive},
                    "two": {"window": "full", "durationMinutes": 2, "resources": exclusive},
                    "three": {"window": "late", "durationMinutes": 1, "resources": exclusive},
                }
            },
        }
    )
    assert solve(fleet)["a"] == {
        "one": Start(hour=0, minute=2),
        "two": Start(hour=0, minute=0),
        "three": Start(hour=0, minute=3),
    }


def test_weekly_dependency_belongs_to_the_day_the_window_opens() -> None:
    job = {"window": "night", "every": {"weeks": 1}, "durationMinutes": 15}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "23:45", "end": "00:15", "weekdays": ["Sun"]}},
            "hosts": {"a": {"dump": job, "copy": job | {"after": ["dump"]}}},
        }
    )
    assert solve(fleet)["a"] == {
        "dump": Start(hour=23, minute=45, weekday="Sun"),
        "copy": Start(hour=0, minute=0, weekday="Mon"),
    }
    original = plan(fleet, {})
    fleet.windows["night"].end = "01:00"
    assert plan(fleet, original) == original


@pytest.mark.parametrize("recovery", [0, 5])
def test_allocate_constrained_job_before_flexible_job(recovery: int) -> None:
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
                        "durationMinutes": 30 - recovery,
                        "recoveryMinutes": recovery,
                        "resources": {"hosts": {"b": "exclusive"}},
                    }
                },
            },
        }
    )
    assert solve(fleet) == {
        "a": {"copy": Start(hour=3, minute=30)},
        "b": {"reboot": Start(hour=3, minute=0)},
    }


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
        "a": {"dump": Start(hour=23, minute=50), "backup": Start(hour=0, minute=0)},
        "b": {"dump": Start(hour=23, minute=50), "offload": Start(hour=0, minute=10)},
    }


def test_impossible_dependency() -> None:
    job = {"window": "night", "durationMinutes": 10}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "01:00", "end": "01:20"}},
            "hosts": {
                "a": {"dump": job | {"recoveryMinutes": 1}, "backup": job | {"after": ["dump"]}}
            },
        }
    )
    with pytest.raises(Infeasible, match=r"a.backup after a.dump"):
        solve(fleet)


def test_weekly_group_uses_both_weekend_days() -> None:
    job = {
        "window": "weekend",
        "durationMinutes": 30,
        "every": {"weeks": 1},
        "resources": {"groups": {"builders": "exclusive"}},
    }
    fleet = Fleet.model_validate(
        {
            "windows": {"weekend": {"start": "02:00", "end": "02:30", "weekdays": ["Sat", "Sun"]}},
            "hosts": {host: {"upgrade": job} for host in ("a", "b")},
        }
    )
    assert {jobs["upgrade"] for jobs in solve(fleet).values()} == {
        Start(hour=2, minute=0, weekday="Sat"),
        Start(hour=2, minute=0, weekday="Sun"),
    }


@pytest.mark.parametrize("access", ["exclusive", "shared"])
def test_alternate_weeks_avoid_collisions(access: str) -> None:
    job = {
        "window": "night",
        "every": {"weeks": 2},
        "durationMinutes": 30,
        "resources": {"hosts": {"a": access}},
    }
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "01:00", "end": "01:30", "weekdays": ["Tue"]}},
            "hosts": {"a": {"one": job, "two": job}},
        }
    )
    assert set(solve(fleet)["a"].values()) == {
        Start(hour=1, minute=0, weekday="Tue", week=0),
        Start(hour=1, minute=0, weekday="Tue", week=1),
    }


def test_fortnightly_dependency_crosses_week_boundary() -> None:
    job = {"window": "night", "every": {"weeks": 2}, "durationMinutes": 15}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "23:45", "end": "00:15", "weekdays": ["Sun"]}},
            "hosts": {"a": {"dump": job, "copy": job | {"after": ["dump"]}}},
        }
    )
    result = solve(fleet)["a"]
    assert result["dump"].week is not None
    assert result["copy"] == Start(hour=0, minute=0, weekday="Mon", week=1 - result["dump"].week)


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
                    "copy": {"window": "late", "durationMinutes": 30, "every": {"weeks": 2}},
                    "reboot": {
                        "window": "early",
                        "durationMinutes": 10,
                        "every": {"weeks": 1} if cadence == "weekly" else {"days": 1},
                        "resources": {"hosts": {"a": "exclusive"}},
                    },
                }
            },
        }
    )
    with pytest.raises(Infeasible, match="host:a"):
        solve(fleet)
