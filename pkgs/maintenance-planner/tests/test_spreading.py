from maintenance_planner.models import Fleet, minutes
from maintenance_planner.solver import solve


def starts(end: str, names: list[str]) -> dict[str, int]:
    job = {"window": "night", "durationMinutes": 30}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "00:00", "end": end}},
            "hosts": {"a": dict.fromkeys(names, job)},
        }
    )
    return {key: minutes(time.calendar) for key, time in solve(fleet)["a"].items()}


def test_spare_capacity_is_distributed_evenly() -> None:
    plan = starts("02:30", ["a", "b", "c"])
    assert sorted(plan.values()) == [0, 60, 120]
    assert plan == starts("02:30", ["c", "b", "a"])


def test_avoid_parallel_work_when_possible() -> None:
    assert sorted(starts("01:30", ["a", "b", "c"]).values()) == [0, 30, 60]


def test_tight_window_minimizes_overlapping_pairs_before_spacing() -> None:
    times = sorted(starts("01:00", ["a", "b", "c"]).values())
    assert times in ([0, 0, 30], [0, 30, 30])


def test_only_compatible_jobs_overlap_when_necessary() -> None:
    job = {"window": "night", "durationMinutes": 30}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "00:00", "end": "01:00"}},
            "hosts": {
                "a": {
                    "upgrade": job | {"resources": {"hosts": {"a": "exclusive"}}},
                    "backup": job,
                    "scan": job,
                }
            },
        }
    )
    result = solve(fleet)["a"]
    assert result["backup"] == result["scan"] != result["upgrade"]
