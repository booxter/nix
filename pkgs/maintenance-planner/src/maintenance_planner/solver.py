from dataclasses import dataclass
from itertools import combinations

from maintenance_planner.models import DAY, DAYS, WEEK, Fleet, Schedule, Task, minutes
from maintenance_planner.validation import validate
from ortools.sat.python import cp_model as cp


class Infeasible(ValueError):
    """No assignment can satisfy the declared requirements."""


@dataclass(frozen=True)
class Placement:
    task: Task
    day: cp.IntVar
    minute: cp.IntVar

    @property
    def start(self) -> cp.LinearExpr:
        return self.day * DAY + self.minute

    def render(self, solver: cp.CpSolver) -> str:
        day, clock = divmod(solver.value(self.start), DAY)
        prefix = "" if self.task.daily else f"{DAYS[day % 7]} "
        return f"{prefix}{clock // 60:02}:{clock % 60:02}"


def _place(model: cp.CpModel, task: Task) -> Placement:
    window = task.window
    days = [0] if task.daily else sorted(DAYS.index(day) for day in window.weekdays)
    day = model.new_int_var_from_domain(cp.Domain.from_values(days), task.name + ".day")
    minute = model.new_int_var(minutes(window.start), window.finish - task.duration, task.name)
    return Placement(task, day, minute)


def _separate(model: cp.CpModel, a: Placement, b: Placement) -> cp.Constraint:
    # A daily job repeats at the same clock time on every weekday. Only two
    # weekly jobs need their weekdays in the circular distance calculation.
    if a.task.daily or b.task.daily:
        period = DAY
        distance = b.minute - a.minute
    else:
        period = WEEK
        distance = b.start - a.start

    # Each start is within two periods of zero, including overnight spill.
    # B must fit between the end of A and the next occurrence of A.
    domain = cp.Domain.from_intervals(
        [
            [offset + a.task.duration, offset + period - b.task.duration]
            for offset in (-2 * period, -period, 0, period)
        ]
    )
    return model.add_linear_expression_in_domain(distance, domain)


def _constraints(model: cp.CpModel, jobs: dict[str, Placement]) -> dict[int, str]:
    reasons: dict[int, str] = {}

    def require(reason: str) -> cp.IntVar:
        flag: cp.IntVar = model.new_bool_var(reason)
        model.add_assumption(flag)
        reasons[flag.index] = reason
        return flag

    for job in jobs.values():
        for name in job.task.after:
            prior = jobs[name]
            required = require(f"{job.task.name} after {name}")
            constraints: list[cp.Constraint] = [
                model.add(job.minute >= prior.minute + prior.task.duration)
            ]
            if not prior.task.daily:
                constraints.append(model.add(job.day == prior.day))
            for constraint in constraints:
                constraint.only_enforce_if(required)

    for a, b in combinations(jobs.values(), 2):
        left, right = a.task.resources, b.task.resources
        for resource in sorted(left.keys() & right.keys()):
            if "exclusive" in (left[resource], right[resource]):
                reason = f"{a.task.name} and {b.task.name} need {resource}"
                _separate(model, a, b).only_enforce_if(require(reason))
                break
    return reasons


def solve(fleet: Fleet) -> Schedule:
    model = cp.CpModel()
    jobs = {name: _place(model, task) for name, task in fleet.tasks().items()}
    reasons = _constraints(model, jobs)
    solver = cp.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_deterministic_time = 10
    status = solver.solve(model)
    if status == cp.INFEASIBLE:
        causes = solver.sufficient_assumptions_for_infeasibility()
        raise Infeasible("; ".join(reasons[index] for index in causes))
    if status not in (cp.OPTIMAL, cp.FEASIBLE):
        raise RuntimeError(f"maintenance search ended with {solver.status_name(status)}")

    schedule: Schedule = {}
    for key, job in jobs.items():
        host, name = key.split(".")
        schedule.setdefault(host, {})[name] = job.render(solver)
    validate(fleet, schedule)
    return schedule
