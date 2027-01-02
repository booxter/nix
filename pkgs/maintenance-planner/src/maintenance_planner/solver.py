from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations
from math import gcd, lcm

from maintenance_planner.models import DAY, DAYS, Fleet, Schedule, Start, StartTimes, Task, minutes
from maintenance_planner.validation import validate, window_start
from ortools.sat.python import cp_model as cp


class Infeasible(ValueError):
    """No assignment can satisfy the declared requirements."""


@dataclass(frozen=True)
class Placement:
    task: Task
    day: cp.IntVar
    minute: cp.IntVar
    previous: Start | None

    @property
    def start(self) -> cp.LinearExpr:
        return self.day * DAY + self.minute

    def render(self, solver: cp.CpSolver) -> Start:
        day, clock = divmod(solver.value(self.start), DAY)
        hour, minute = divmod(clock, 60)
        return Start(
            hour=hour,
            minute=minute,
            weekday=None if self.task.daily else DAYS[day % 7],
            week=(day % self.task.period) // 7 if self.task.period > 7 else None,
        )


def _place(model: cp.CpModel, task: Task, previous: Start | None) -> Placement:
    window = task.window
    days = (
        [0]
        if task.daily
        else [day for day in range(task.period) if DAYS[day % 7] in window.weekdays]
    )
    day = model.new_int_var_from_domain(cp.Domain.from_values(days), task.name + ".day")
    minute = model.new_int_var(
        minutes(window.start), window.finish - task.reserved_minutes, task.name
    )
    return Placement(task, day, minute, previous)


def _distance(model: cp.CpModel, a: Placement, b: Placement) -> tuple[cp.LinearExpr, int]:
    # Across the common cycle, all differences between occurrences are
    # congruent modulo the GCD of their periods. Only the closest pair matters.
    period = gcd(a.task.period, b.task.period) * DAY
    distance = b.minute - a.minute if period == DAY else b.start - a.start
    limit = max(a.task.period, b.task.period) * DAY // period if period > DAY else 1
    offset = model.new_int_var(-limit, limit + 1, "periods")
    forward = distance + period * offset
    model.add_linear_constraint(forward, 0, period - 1)
    return forward, period


def _constraints(
    model: cp.CpModel, jobs: dict[str, Placement], moves: list[cp.IntVar]
) -> dict[int, str]:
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
                cycles = job.task.period // prior.task.period
                repeat = model.new_int_var(0, cycles - 1, "repeat")
                constraints.append(model.add(job.day == prior.day + repeat * prior.task.period))
            for constraint in constraints:
                constraint.only_enforce_if(required)

    overlaps, gaps, horizon = _resources(model, jobs, require)
    # One move outweighs all overlaps, and one overlap outweighs all spacing gains.
    weight = len(gaps) * (horizon // 2) + 1
    penalties = (len(overlaps) + 1) * sum(moves) + sum(overlaps)
    model.minimize(weight * penalties - sum(gaps))
    return reasons


def _resources(
    model: cp.CpModel, jobs: dict[str, Placement], require: Callable[[str], cp.IntVar]
) -> tuple[list[cp.IntVar], list[cp.IntVar], int]:
    horizon = lcm(7, *(job.task.period for job in jobs.values())) * DAY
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
                gaps[resource] = model.new_int_var(0, horizon // 2, resource)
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

    return overlaps, list(gaps.values()), horizon


def _moves(model: cp.CpModel, jobs: dict[str, Placement]) -> list[cp.IntVar]:
    moves: list[cp.IntVar] = []
    for job in jobs.values():
        if job.previous is None:
            continue
        day, clock = window_start(job.task, job.previous)
        previous = day * DAY + clock
        moved: cp.IntVar = model.new_bool_var(f"{job.task.name}.moved")
        keep: cp.Constraint = model.add(job.start == previous)
        change: cp.Constraint = model.add(job.start != previous)
        keep.only_enforce_if(~moved)
        change.only_enforce_if(moved)
        moves.append(moved)
    return moves


def solve(fleet: Fleet, current: Schedule | None = None) -> StartTimes:
    model = cp.CpModel()
    jobs = {}
    for key, task in fleet.tasks().items():
        host, name = key.split(".")
        slot = (current or {}).get(host, {}).get(name)
        previous = None
        if slot and slot.every == fleet.hosts[host][name].every:
            previous = slot.start
        jobs[key] = _place(model, task, previous)

    moves = _moves(model, jobs)
    reasons = _constraints(model, jobs, moves)
    solver = cp.CpSolver()
    solver.parameters.num_workers = 1
    # Bound optimization by solver work rather than machine speed.
    solver.parameters.max_deterministic_time = 1
    # Spend that budget on discrete placements instead of LP relaxations.
    solver.parameters.linearization_level = 0
    # Rephasing produced different placements on Darwin and Linux even
    # with one worker and the same deterministic work budget.
    solver.parameters.polarity_rephase_increment = 0

    # A bounded optimization can stop before finding a zero-move solution.
    # Relax the old starts only after proving they cannot all be kept.
    if moves:
        fixed = model.clone()
        fixed.add(sum(moves) == 0)
        status = solver.solve(fixed)
        if status == cp.INFEASIBLE:
            status = solver.solve(model)
    else:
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
