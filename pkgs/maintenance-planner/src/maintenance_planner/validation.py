import re
from itertools import combinations

from maintenance_planner.models import DAY, DAYS, WEEK, Fleet, StartTimes, Task, minutes


def _start(task: Task, value: str) -> int:
    match = re.fullmatch(r"(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun) )?([01]\d|2[0-3]):([0-5]\d)", value)
    if not match or (match[1] is None) != task.daily:
        raise ValueError(f"invalid schedule for {task.name}: {value}")
    day = 0 if task.daily else DAYS.index(match[1])
    clock = int(match[2]) * 60 + int(match[3])
    # Attach post-midnight runs to the day on which the window opened.
    if clock < minutes(task.window.start):
        day = (day - 1) % 7
        clock += DAY
    if DAYS[day] not in task.window.weekdays or clock + task.reserved_minutes > task.window.finish:
        raise ValueError(f"{task.name} outside window at {value}")
    return clock if task.daily else day * DAY + clock


def _runs(task: Task, start: int) -> dict[int, int]:
    if task.daily:
        return {day: day * DAY + start for day in range(7)}
    day = (start - minutes(task.window.start)) // DAY
    return {day: start}


def validate(fleet: Fleet, schedule: StartTimes) -> None:
    tasks = fleet.tasks()
    if unknown := schedule.keys() - fleet.hosts.keys():
        raise ValueError(f"schedule contains unknown hosts {sorted(unknown)}")
    for host, jobs in fleet.hosts.items():
        if diff := jobs.keys() ^ schedule.get(host, {}).keys():
            raise ValueError(f"schedule does not match {host}: {sorted(diff)}")

    runs: dict[str, dict[int, int]] = {}
    for key, task in tasks.items():
        host, job = key.split(".")
        runs[key] = _runs(task, _start(task, schedule[host][job]))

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
                    if (left - right) % WEEK < b.reserved_minutes or (
                        right - left
                    ) % WEEK < a.reserved_minutes:
                        raise ValueError(f"{a.name} and {b.name} overlap on {resource}")
