import argparse
import json
import sys
from pathlib import Path

from atomic_file_writes import write_text_atomic
from maintenance_planner.models import Fleet, Schedule
from maintenance_planner.solver import solve
from pydantic import TypeAdapter


def report(
    fleets: dict[str, Fleet],
    current: Schedule,
    planned: Schedule,
    host_filter: str | None,
    job_filter: str | None,
) -> None:
    realms = {host: realm for realm, fleet in fleets.items() for host in fleet.hosts}
    rows = []
    for host in sorted(current.keys() | planned.keys()):
        if host_filter and host != host_filter:
            continue
        old, new = current.get(host, {}), planned.get(host, {})
        for name in sorted(old.keys() | new.keys()):
            if job_filter and name != job_filter:
                continue
            realm = realms.get(host, "-")
            duration = "-"
            if name in new:
                duration = f"{fleets[realm].hosts[host][name].duration_minutes}m"
            status = "current" if old.get(name) == new.get(name) else "drifted"
            rows.append(
                (realm, host, name, old.get(name, "-"), new.get(name, "-"), duration, status)
            )

    if not rows and (host_filter or job_filter):
        raise ValueError("no maintenance jobs match the filters")
    header = ("REALM", "HOST", "JOB", "COMMITTED", "PLANNED", "RESERVED", "STATUS")
    widths = [max(map(len, column)) for column in zip(header, *rows, strict=True)]
    for row in [header, *rows]:
        print(
            "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        )


def run(args: list[str], *, write: bool, root: Path) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("fleet", type=Path, help=argparse.SUPPRESS)
    if not write:
        parser.add_argument("--host")
        parser.add_argument("--job")
    options = parser.parse_args(args)
    path = root / "inventory/maintenance-schedules.json"
    try:
        fleets = TypeAdapter(dict[str, Fleet]).validate_json(options.fleet.read_bytes())
        planned: Schedule = {}
        for realm, fleet in sorted(fleets.items()):
            try:
                planned.update(solve(fleet))
            except (ValueError, RuntimeError) as error:
                raise ValueError(f"{realm}: {error}") from error
        if not path.parent.is_dir():
            raise ValueError("run from the checkout root")
        current: Schedule = {}
        if path.exists():
            current = TypeAdapter(Schedule).validate_json(path.read_bytes())
        report(
            fleets,
            current,
            planned,
            None if write else options.host,
            None if write else options.job,
        )
        if current == planned:
            return 0
        if not write:
            print("Maintenance schedules differ. Run nix run .#maint-update", file=sys.stderr)
            return 1
        content = json.dumps(planned, indent=2, sort_keys=True) + "\n"
        write_text_atomic(path, content, create_mode=0o644)
        return 0
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


def show() -> int:
    return run(sys.argv[1:], write=False, root=Path.cwd())


def update() -> int:
    return run(sys.argv[1:], write=True, root=Path.cwd())
