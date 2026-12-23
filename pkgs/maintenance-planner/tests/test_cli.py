import json
from pathlib import Path

import pytest
from maintenance_planner.cli import run


def test_drift_and_regeneration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inventory = tmp_path / "inventory"
    inventory.mkdir()
    path = inventory / "maintenance-schedules.json"
    source = tmp_path / "input.json"
    job = {"window": "early", "durationMinutes": 30}
    fleet = {
        "windows": {"early": {"start": "03:30", "end": "04:00"}},
        "hosts": {"a": {"upgrade": job}, "b": {"backup": job}},
    }
    source.write_text(json.dumps({"home": fleet}))
    args = [str(source)]
    assert run(args, write=False, root=tmp_path) == 1
    assert not path.exists()
    assert run(args, write=True, root=tmp_path) == 0
    slot = {"start": "03:30", "durationMinutes": 30}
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
    before = path.read_bytes()
    job["durationMinutes"] = 31
    source.write_text(json.dumps({"home": fleet}))
    assert run(args, write=True, root=tmp_path) == 1
    assert "exceeds" in capsys.readouterr().err
    assert path.read_bytes() == before
