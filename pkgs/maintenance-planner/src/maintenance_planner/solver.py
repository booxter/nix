from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations

from maintenance_planner.models import DAY, DAYS, WEEK, Fleet, StartTimes, Task, minutes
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
    minute = model.new_int_var(
        minutes(window.start), window.finish - task.reserved_minutes, task.name
    )
    return Placement(task, day, minute)


def _distance(model: cp.CpModel, a: Placement, b: Placement) -> tuple[cp.LinearExpr, int]:
    # A daily job repeats at the same clock time on every weekday. Only two
    # weekly jobs need their weekdays in the circular distance calculation.
    if a.task.daily or b.task.daily:
        period = DAY
        distance = b.minute - a.minute
    else:
        period = WEEK
        distance = b.start - a.start

    # Both starts are within two periods of zero, including overnight spill.
    # Choose the occurrence of B at or immediately following A.
    offset = model.new_int_var(-1, 2, "periods")
    forward = distance + period * offset
    model.add_linear_constraint(forward, 0, period - 1)
    return forward, period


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
                model.add(job.minute >= prior.minute + prior.task.reserved_minutes)
            ]
            if not prior.task.daily:
                constraints.append(model.add(job.day == prior.day))
            for constraint in constraints:
                constraint.only_enforce_if(required)

    _resources(model, jobs, require)
    return reasons


def _resources(
    model: cp.CpModel, jobs: dict[str, Placement], require: Callable[[str], cp.IntVar]
) -> None:
    overlaps: list[cp.IntVar] = []
    gaps: dict[str, cp.IntVar] = {}
    for a, b in combinations(jobs.values(), 2):
        left, right = a.task.resources, b.task.resources
        common = sorted(left.keys() & right.keys())
        if not common:
            continue
        forward, period = _distance(model, a, b)
        for resource in common:
            if resource not in gaps:
                gaps[resource] = model.new_int_var(0, WEEK // 2, resource)
            model.add(forward >= gaps[resource])
            model.add(period - forward >= gaps[resource])

        # B must fit between the end of A and the next occurrence of A.
        separate: cp.Constraint = model.add_linear_constraint(
            forward, a.task.reserved_minutes, period - b.task.reserved_minutes
        )
        exclusive = [r for r in common if "exclusive" in (left[r], right[r])]
        if exclusive:
            reason = f"{a.task.name} and {b.task.name} need {exclusive[0]}"
            separate.only_enforce_if(require(reason))
        else:
            overlap: cp.IntVar = model.new_bool_var("overlap")
            overlaps.append(overlap)
            separate.only_enforce_if(~overlap)

    # One fewer overlapping pair outweighs every possible gain in spacing.
    weight = len(gaps) * (WEEK // 2) + 1
    model.minimize(weight * sum(overlaps) - sum(gaps.values()))


def solve(fleet: Fleet) -> StartTimes:
    model = cp.CpModel()
    jobs = {name: _place(model, task) for name, task in fleet.tasks().items()}
    reasons = _constraints(model, jobs)
    solver = cp.CpSolver()
    solver.parameters.num_workers = 1
    # Bound optimization by solver work rather than machine speed.
    solver.parameters.max_deterministic_time = 1
    # Spend that budget on discrete placements instead of LP relaxations.
    solver.parameters.linearization_level = 0
    # Rephasing produced different placements on Darwin and Linux even
    # with one worker and the same deterministic work budget.
    solver.parameters.polarity_rephase_increment = 0
    status = solver.solve(model)
    if status == cp.INFEASIBLE:
        causes = solver.sufficient_assumptions_for_infeasibility()
        raise Infeasible("; ".join(reasons[index] for index in causes))
    if status not in (cp.OPTIMAL, cp.FEASIBLE):
        raise RuntimeError(f"maintenance search ended with {solver.status_name(status)}")

    schedule: StartTimes = {}
    for key, job in jobs.items():
        host, name = key.split(".")
        schedule.setdefault(host, {})[name] = job.render(solver)
    validate(fleet, schedule)
    return schedule
