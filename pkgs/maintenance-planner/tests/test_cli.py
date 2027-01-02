import json
from pathlib import Path

import pytest
from maintenance_planner.cli import run


def test_rebalance_uses_newly_available_space(tmp_path: Path) -> None:
    path = tmp_path / "inventory" / "maintenance-schedules.json"
    path.parent.mkdir()
    source = tmp_path / "input.json"
    args = [str(source)]
    job = {"window": "night", "durationMinutes": 15}
    window = {"start": "01:00", "end": "01:30"}
    fleet = {"windows": {"night": window}, "hosts": {"a": {"scan": job, "copy": job}}}
    source.write_text(json.dumps({"home": fleet}))
    assert run(args, write=True, root=tmp_path) == 0
    before = path.read_bytes()

    window["end"] = "02:15"
    source.write_text(json.dumps({"home": fleet}))
    assert run(args, write=False, root=tmp_path) == 0
    assert run(args, write=True, root=tmp_path) == 0
    assert path.read_bytes() == before

    assert run([*args, "--rebalance"], write=True, root=tmp_path) == 0
    slots = json.loads(path.read_bytes())["a"]
    assert sorted(slot["start"]["hour"] for slot in slots.values()) == [1, 2]
    assert run(args, write=False, root=tmp_path) == 0


def test_drift_and_regeneration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inventory = tmp_path / "inventory"
    inventory.mkdir()
    path = inventory / "maintenance-schedules.json"
    source = tmp_path / "input.json"
    job: dict[str, object] = {"window": "early", "durationMinutes": 30}
    window: dict[str, object] = {"start": "03:30", "end": "04:00"}
    fleet = {
        "windows": {"early": window},
        "hosts": {"a": {"upgrade": job}, "b": {"backup": job}},
    }
    source.write_text(json.dumps({"home": fleet}))
    args = [str(source)]
    assert run(args, write=False, root=tmp_path) == 1
    assert not path.exists()
    assert run(args, write=True, root=tmp_path) == 0
    slot = {
        "start": {"hour": 3, "minute": 30},
        "every": {"days": 1},
        "durationMinutes": 30,
        "recoveryMinutes": 0,
    }
    assert json.loads(path.read_bytes()) == {
        "a": {"upgrade": slot | {"actions": ["upgrade"]}},
        "b": {"backup": slot | {"actions": ["backup"]}},
    }
    capsys.readouterr()
    assert run([*args, "--host", "b", "--job", "backup"], write=False, root=tmp_path) == 0
    output = capsys.readouterr().out
    assert "backup" in output and "upgrade" not in output
    assert run([*args, "--host", "typo"], write=False, root=tmp_path) == 1

    path.write_text(json.dumps({"removed": {"old": slot | {"actions": ["old"]}}}))
    assert run(args, write=False, root=tmp_path) == 1
    assert "removed" in capsys.readouterr().out
    window["weekdays"] = ["Mon"]
    job["every"] = {"weeks": 2}
    job["resources"] = {"groups": {"shared-storage": "exclusive"}}
    source.write_text(json.dumps({"home": fleet}))
    assert run(args, write=True, root=tmp_path) == 0
    slots = json.loads(path.read_bytes())
    assert {slots["a"]["upgrade"]["start"]["week"], slots["b"]["backup"]["start"]["week"]} == {0, 1}
    assert slots["a"]["upgrade"]["every"] == {"weeks": 2}
    assert "week " in capsys.readouterr().out

    before = path.read_bytes()
    job["durationMinutes"] = 31
    source.write_text(json.dumps({"home": fleet}))
    assert run(args, write=True, root=tmp_path) == 1
    assert "exceeds" in capsys.readouterr().err
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("actions", "duration", "recovery", "difference"),
    [
        (["upgrade"], 30, 0, "upgrade => upgrade → reboot"),
        (["reboot", "upgrade"], 30, 0, "reboot → upgrade => upgrade → reboot"),
        (["upgrade", "reboot"], 20, 0, "20m => 30m"),
        (["upgrade", "reboot"], 30, 5, "35m => 30m"),
    ],
)
def test_drift_without_a_start_change(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    actions: list[str],
    duration: int,
    recovery: int,
    difference: str,
) -> None:
    path = tmp_path / "inventory" / "maintenance-schedules.json"
    path.parent.mkdir()
    old = {
        "start": {"hour": 3, "minute": 30},
        "every": {"days": 1},
        "actions": actions,
        "durationMinutes": duration,
        "recoveryMinutes": recovery,
    }
    path.write_text(json.dumps({"a": {"upgrade": old}}))

    source = tmp_path / "input.json"
    job = {"window": "night", "durationMinutes": 30, "actions": ["upgrade", "reboot"]}
    fleet = {
        "windows": {"night": {"start": "03:30", "end": "04:00"}},
        "hosts": {"a": {"upgrade": job}},
    }
    source.write_text(json.dumps({"home": fleet}))
    args = [str(source)]
    assert run(args, write=False, root=tmp_path) == 1
    assert difference in capsys.readouterr().out
    assert run(args, write=True, root=tmp_path) == 0
    assert json.loads(path.read_bytes())["a"]["upgrade"] == {
        "start": {"hour": 3, "minute": 30},
        "every": {"days": 1},
        "durationMinutes": 30,
        "recoveryMinutes": 0,
        "actions": ["upgrade", "reboot"],
    }
    assert run(args, write=False, root=tmp_path) == 0
