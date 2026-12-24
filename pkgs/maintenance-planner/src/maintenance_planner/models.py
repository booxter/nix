from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

DAY = 1440
Weekday = Literal["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAYS: tuple[Weekday, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

type Name = Annotated[str, Field(pattern=r"^[^.\s]+$")]
type Clock = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
type Mode = Literal["shared", "exclusive"]
type Actions = Annotated[list[Name], Field(min_length=1)]


def minutes(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


class Declaration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, alias_generator=to_camel)


class Daily(Declaration):
    days: Literal[1] = 1


class Weekly(Declaration):
    weeks: int = Field(gt=0, le=2)


class Start(Declaration, frozen=True):
    hour: int = Field(ge=0, lt=24)
    minute: int = Field(ge=0, lt=60)
    week: int | None = Field(default=None, ge=0)
    weekday: Weekday | None = None

    @property
    def minutes(self) -> int:
        return self.hour * 60 + self.minute

    @property
    def calendar(self) -> str:
        prefix = f"{self.weekday} " if self.weekday else ""
        return f"{prefix}{self.hour:02}:{self.minute:02}"

    def check_period(self, period: int) -> None:
        if (self.weekday is None) != (period == 1):
            raise ValueError("invalid schedule weekday for recurrence")
        if (self.week is None) != (period <= 7) or (self.week or 0) * 7 >= period:
            raise ValueError("invalid schedule week for recurrence")


type StartTimes = dict[str, dict[str, Start]]


def period_days(every: Daily | Weekly) -> int:
    return 1 if isinstance(every, Daily) else 7 * every.weeks


class Reservation(Declaration):
    actions: Actions
    duration_minutes: int = Field(gt=0, alias="durationMinutes")
    every: Weekly | Daily
    recovery_minutes: int = Field(ge=0, alias="recoveryMinutes")
    start: Start

    @model_validator(mode="after")
    def check_start(self) -> Self:
        self.start.check_period(period_days(self.every))
        return self


type Schedule = dict[Name, dict[Name, Reservation]]


class Window(Declaration):
    start: Clock
    end: Clock
    weekdays: list[Weekday] = Field(default_factory=lambda: list(DAYS))

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if self.start == self.end:
            raise ValueError("empty window")
        if not self.weekdays:
            raise ValueError("invalid weekdays")
        return self

    @property
    def finish(self) -> int:
        return minutes(self.end) + (DAY if self.end < self.start else 0)


class Resources(Declaration):
    hosts: dict[Name, Mode] = Field(default_factory=dict)
    groups: dict[Name, Mode] = Field(default_factory=dict)


class Job(Declaration):
    window: Name
    actions: Actions | None = None
    duration_minutes: int = Field(gt=0)
    recovery_minutes: int = Field(default=0, ge=0)
    every: Weekly | Daily = Field(default_factory=Daily)
    resources: Resources = Field(default_factory=Resources)
    after: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Task:
    name: str
    window: Window
    reserved_minutes: int
    period: int
    resources: dict[str, Mode]
    after: tuple[str, ...]

    @property
    def daily(self) -> bool:
        return self.period == 1


class Fleet(Declaration):
    windows: dict[Name, Window]
    hosts: dict[Name, dict[Name, Job]]

    def tasks(self) -> dict[str, Task]:
        tasks = {
            f"{host}.{name}": self._task(host, name, job)
            for host, jobs in sorted(self.hosts.items())
            for name, job in sorted(jobs.items())
        }
        for task in tasks.values():
            for dependency in task.after:
                if dependency not in tasks:
                    raise ValueError(f"{task.name} requires unknown job {dependency}")
                if task.period % tasks[dependency].period:
                    raise ValueError(f"{task.name} requires incompatible interval for {dependency}")
        try:
            TopologicalSorter({key: task.after for key, task in tasks.items()}).prepare()
        except CycleError as error:
            raise ValueError("dependency cycle: " + " -> ".join(error.args[1])) from error
        return tasks

    def _task(self, host: str, name: str, job: Job) -> Task:
        key = f"{host}.{name}"
        if job.window not in self.windows:
            raise ValueError(f"{key} has unknown window {job.window}")
        window = self.windows[job.window]
        reserved = job.duration_minutes + job.recovery_minutes
        if reserved > window.finish - minutes(window.start):
            raise ValueError(f"{key} exceeds window {job.window}")
        period = period_days(job.every)
        if period == 1 and set(window.weekdays) != set(DAYS):
            raise ValueError(f"daily {key} requires all weekdays")
        unknown = job.resources.hosts.keys() - self.hosts.keys()
        if unknown:
            raise ValueError(f"{key} requires unknown hosts {sorted(unknown)}")
        resources: dict[str, Mode] = {f"host:{host}": "shared"}
        resources.update({f"host:{h}": mode for h, mode in job.resources.hosts.items()})
        resources.update({f"group:{g}": mode for g, mode in job.resources.groups.items()})
        after = tuple(sorted(dep if "." in dep else f"{host}.{dep}" for dep in job.after))
        return Task(key, window, reserved, period, resources, after)
