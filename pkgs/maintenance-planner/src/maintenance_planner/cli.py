import argparse
import sys
from pathlib import Path

from atomic_file_writes import write_text_atomic
from maintenance_planner.models import Daily, Fleet, Reservation, Schedule
from maintenance_planner.solver import solve
from pydantic import TypeAdapter
from tabulate import tabulate


def plan(fleet: Fleet, current: Schedule) -> Schedule:
    schedule: Schedule = {}
    for host, starts in solve(fleet, current).items():
        schedule[host] = {}
        for name, start in starts.items():
            job = fleet.hosts[host][name]
            schedule[host][name] = Reservation(
                start=start,
                every=job.every,
                durationMinutes=job.duration_minutes,
                recoveryMinutes=job.recovery_minutes,
                actions=job.actions or [name],
            )
    return schedule


def columns(slot: Reservation | None) -> tuple[str, ...]:
    if slot is None:
        return ("-",) * 6
    recurrence = "daily"
    if not isinstance(slot.every, Daily):
        recurrence = (
            "weekly"
            if slot.start.week is None
            else f"week {slot.start.week + 1}/{slot.every.weeks}"
        )
    return (
        slot.start.calendar,
        recurrence,
        f"{slot.duration_minutes}m",
        f"{slot.recovery_minutes}m",
        f"{slot.duration_minutes + slot.recovery_minutes}m",
        " → ".join(slot.actions),
    )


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
            before, after = old.get(name), new.get(name)
            status = "current" if before == after else "drifted"
            details = [
                left if left == right else f"{left} => {right}"
                for left, right in zip(columns(before), columns(after), strict=True)
            ]
            rows.append((realm, host, name, *details, status))

    if not rows and (host_filter or job_filter):
        raise ValueError("no maintenance jobs match the filters")
    header = (
        "REALM",
        "HOST",
        "JOB",
        "START",
        "RECURRENCE",
        "EXECUTION",
        "RECOVERY",
        "RESERVED",
        "ACTIONS",
        "STATUS",
    )
    print(tabulate(rows, headers=header, disable_numparse=True))


def run(args: list[str], *, write: bool, root: Path) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("fleet", type=Path, help=argparse.SUPPRESS)
    if write:
        parser.add_argument(
            "--rebalance",
            action="store_true",
            help="Replan all jobs from scratch. By default, keep existing starts when feasible.",
        )
    else:
        parser.add_argument("--host")
        parser.add_argument("--job")
    options = parser.parse_args(args)
    path = root / "inventory/maintenance-schedules.json"
    try:
        fleets = TypeAdapter(dict[str, Fleet]).validate_json(options.fleet.read_bytes())
        if not path.parent.is_dir():
            raise ValueError("run from the checkout root")
        schedules: TypeAdapter[Schedule] = TypeAdapter(Schedule)
        current: Schedule = {}
        if path.exists():
            current = schedules.validate_json(path.read_bytes())

        baseline = {} if write and options.rebalance else current
        planned: Schedule = {}
        for realm, fleet in sorted(fleets.items()):
            try:
                planned.update(plan(fleet, baseline))
            except (ValueError, RuntimeError) as error:
                raise ValueError(f"{realm}: {error}") from error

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
        ordered = dict(sorted(planned.items()))
        content = (
            schedules.dump_json(ordered, by_alias=True, exclude_none=True, indent=2).decode() + "\n"
        )
        write_text_atomic(path, content, create_mode=0o644)
        return 0
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


def show() -> int:
    return run(sys.argv[1:], write=False, root=Path.cwd())


def update() -> int:
    return run(sys.argv[1:], write=True, root=Path.cwd())
