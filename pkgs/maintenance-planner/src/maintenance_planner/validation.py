import re
from itertools import combinations
from math import lcm

from maintenance_planner.models import DAY, DAYS, Fleet, Start, StartTimes, Task, minutes


def _start(task: Task, slot: Start) -> int:
    value = slot.calendar
    if not 0 <= slot.week * 7 < task.period:
        raise ValueError(f"invalid week for {task.name}")
    match = re.fullmatch(r"(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun) )?([01]\d|2[0-3]):([0-5]\d)", value)
    if not match or (match[1] is None) != task.daily:
        raise ValueError(f"invalid schedule for {task.name}: {value}")
    day = 0 if task.daily else slot.week * 7 + DAYS.index(match[1])
    clock = int(match[2]) * 60 + int(match[3])
    # Attach post-midnight runs to the day on which the window opened.
    if clock < minutes(task.window.start):
        day = (day - 1) % task.period
        clock += DAY
    if (
        DAYS[day % 7] not in task.window.weekdays
        or clock + task.reserved_minutes > task.window.finish
    ):
        raise ValueError(f"{task.name} outside window at {value}")
    return clock if task.daily else day * DAY + clock


def _runs(task: Task, start: int, horizon: int) -> dict[int, int]:
    day = (start - minutes(task.window.start)) // DAY
    return {day + i: start + i * DAY for i in range(0, horizon, task.period)}


def validate(fleet: Fleet, schedule: StartTimes) -> None:
    tasks = fleet.tasks()
    if unknown := schedule.keys() - fleet.hosts.keys():
        raise ValueError(f"schedule contains unknown hosts {sorted(unknown)}")
    for host, jobs in fleet.hosts.items():
        if diff := jobs.keys() ^ schedule.get(host, {}).keys():
            raise ValueError(f"schedule does not match {host}: {sorted(diff)}")

    horizon = lcm(7, *(task.period for task in tasks.values()))
    runs: dict[str, dict[int, int]] = {}
    for key, task in tasks.items():
        host, job = key.split(".")
        runs[key] = _runs(task, _start(task, schedule[host][job]), horizon)

    for key, task in tasks.items():
        for dep in task.after:
            for day, start in runs[key].items():
                if day not in runs[dep] or runs[dep][day] + tasks[dep].reserved_minutes > start:
                    raise ValueError(f"{key} must run after {dep} on the same scheduling day")

    for a, b in combinations(tasks.values(), 2):
        for resource in a.resources.keys() & b.resources.keys():
            if a.resources[resource] == b.resources[resource] == "shared":
                continue
            for left in runs[a.name].values():
                for right in runs[b.name].values():
                    if (left - right) % (horizon * DAY) < b.reserved_minutes or (right - left) % (
                        horizon * DAY
                    ) < a.reserved_minutes:
                        raise ValueError(f"{a.name} and {b.name} overlap on {resource}")
