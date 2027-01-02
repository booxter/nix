import os
from pathlib import Path

import pytest
from maintenance_planner.cli import plan
from maintenance_planner.models import Fleet, Reservation, Start
from maintenance_planner.validation import validate


@pytest.mark.parametrize(
    ("every", "fields"),
    [
        ({"days": 1}, {"hour": 24}),
        ({"days": 1}, {"minute": 60}),
        ({"days": 1}, {"week": 0}),
        ({"weeks": 1}, {}),
        ({"weeks": 1}, {"weekday": "Sat", "week": 0}),
        ({"weeks": 2}, {"weekday": "Mon"}),
        ({"weeks": 2}, {"weekday": "Mon", "week": 2}),
    ],
)
def test_invalid_reservation(every: dict[str, int], fields: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Reservation.model_validate(
            {
                "start": {"hour": 0, "minute": 0, **fields},
                "every": every,
                "durationMinutes": 10,
                "recoveryMinutes": 0,
                "actions": ["backup"],
            }
        )


def test_nix_input() -> None:
    fleet = Fleet.model_validate_json(Path(os.environ["MAINTENANCE_INPUT"]).read_bytes())
    schedule = plan(fleet, {})
    assert schedule["source"]["backup"].actions == ["backup"]
    assert schedule["storage"]["upgrade"].actions == ["upgrade"]
    assert schedule["storage"]["reboot"].actions == ["reboot"]
    assert schedule["storage"]["upgrade"].recovery_minutes == 0
    assert schedule["storage"]["reboot"].recovery_minutes == 5
    storage = {
        "upgrade": Start(hour=5, minute=0),
        "reboot": Start(hour=5, minute=30, weekday="Sat"),
    }
    validate(fleet, {"source": {"backup": Start(hour=6, minute=45)}, "storage": storage})
    with pytest.raises(ValueError, match="outside window"):
        validate(fleet, {"source": {"backup": Start(hour=6, minute=46)}, "storage": storage})


def test_storage_client_waits_through_reboot_recovery() -> None:
    fleet = Fleet.model_validate_json(Path(os.environ["MAINTENANCE_INPUT"]).read_bytes())
    storage = {
        "upgrade": Start(hour=5, minute=0),
        "reboot": Start(hour=5, minute=30, weekday="Sat"),
    }
    with pytest.raises(ValueError, match="host:storage"):
        validate(fleet, {"source": {"backup": Start(hour=6, minute=4)}, "storage": storage})
    validate(fleet, {"source": {"backup": Start(hour=6, minute=5)}, "storage": storage})


def test_weekly_reboot_cannot_precede_daily_upgrade() -> None:
    fleet = Fleet.model_validate_json(Path(os.environ["MAINTENANCE_INPUT"]).read_bytes())
    storage = {
        "upgrade": Start(hour=5, minute=30),
        "reboot": Start(hour=5, minute=0, weekday="Sat"),
    }
    with pytest.raises(ValueError, match="must run after"):
        validate(fleet, {"source": {"backup": Start(hour=6, minute=45)}, "storage": storage})


def pair(**changes: object) -> Fleet:
    first = {"window": "night", "durationMinutes": 30}
    return Fleet.model_validate(
        {
            "windows": {"night": {"start": "23:00", "end": "01:00"}},
            "hosts": {"a": {"one": first, "two": first | changes}},
        }
    )


def test_shared_jobs_and_exact_boundaries() -> None:
    validate(pair(), {"a": {"one": Start(hour=23, minute=0), "two": Start(hour=23, minute=0)}})
    exclusive = pair(resources={"hosts": {"a": "exclusive"}})
    validate(exclusive, {"a": {"one": Start(hour=23, minute=45), "two": Start(hour=0, minute=15)}})
    with pytest.raises(ValueError, match="host:a"):
        validate(
            exclusive, {"a": {"one": Start(hour=23, minute=45), "two": Start(hour=0, minute=14)}}
        )


def test_week_boundary_and_cross_host_dependency() -> None:
    job = {"window": "night", "durationMinutes": 30, "every": {"weeks": 1}}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "23:00", "end": "01:00", "weekdays": ["Sun"]}},
            "hosts": {"a": {"one": job}, "b": {"two": job | {"after": ["a.one"]}}},
        }
    )
    validate(
        fleet,
        {
            "a": {"one": Start(hour=23, minute=45, weekday="Sun")},
            "b": {"two": Start(hour=0, minute=15, weekday="Mon")},
        },
    )
    with pytest.raises(ValueError, match=r"after a\.one"):
        validate(
            fleet,
            {
                "a": {"one": Start(hour=23, minute=45, weekday="Sun")},
                "b": {"two": Start(hour=0, minute=10, weekday="Mon")},
            },
        )
    with pytest.raises(ValueError, match="outside window"):
        validate(
            fleet,
            {
                "a": {"one": Start(hour=23, minute=45, weekday="Sat")},
                "b": {"two": Start(hour=0, minute=15, weekday="Mon")},
            },
        )


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"window": "missing"}, "unknown window"),
        ({"durationMinutes": 121}, "exceeds"),
        ({"durationMinutes": 120, "recoveryMinutes": 1}, "exceeds"),
        ({"durationMinutes": 0}, "greater than"),
        ({"recoveryMinutes": -1}, "greater than or equal"),
        ({"actions": []}, "at least 1"),
        ({"resources": {"hosts": {"b": "shared"}}}, "unknown hosts"),
        ({"after": ["missing"]}, "unknown job"),
        ({"after": ["two"]}, "cycle"),
    ],
)
def test_invalid_declarations(changes: dict[str, object], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        pair(**changes).tasks()


def test_invalid_schedules() -> None:
    with pytest.raises(ValueError, match="unknown hosts"):
        validate(pair(), {"b": {}})
    with pytest.raises(ValueError, match="does not match"):
        validate(pair(), {"a": {"one": Start(hour=23, minute=0)}})
    with pytest.raises(ValueError, match="invalid schedule"):
        validate(
            pair(),
            {
                "a": {
                    "one": Start(hour=23, minute=0, weekday="Mon"),
                    "two": Start(hour=23, minute=20),
                }
            },
        )


@pytest.mark.parametrize("end", ["23:00", "24:15", "12:60"])
def test_invalid_window(end: str) -> None:
    with pytest.raises(ValueError):
        Fleet.model_validate({"windows": {"night": {"start": "23:00", "end": end}}, "hosts": {}})


def test_daily_job_cannot_require_a_weekly_predecessor() -> None:
    job = {"window": "night", "durationMinutes": 5}
    fleet = Fleet.model_validate(
        {
            "windows": {"night": {"start": "01:00", "end": "02:00"}},
            "hosts": {
                "a": {
                    "dump": job | {"every": {"weeks": 1}},
                    "copy": job | {"after": ["dump"]},
                }
            },
        }
    )
    with pytest.raises(ValueError, match="incompatible interval"):
        fleet.tasks()


@pytest.mark.parametrize("days", [[], ["Foo"], ["Sat"]])
def test_daily_requires_all_weekdays(days: list[str]) -> None:
    with pytest.raises(ValueError, match="weekdays"):
        Fleet.model_validate(
            {
                "windows": {"night": {"start": "01:00", "end": "02:00", "weekdays": days}},
                "hosts": {"a": {"one": {"window": "night", "durationMinutes": 30}}},
            }
        ).tasks()
