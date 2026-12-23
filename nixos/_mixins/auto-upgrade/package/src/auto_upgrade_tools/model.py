"""Validated unattended maintenance configuration."""

from __future__ import annotations

from datetime import date, time
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class UpgradeHold(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    start_date: date = Field(alias="startDate")
    stop_date: date = Field(alias="stopDate")

    @model_validator(mode="after")
    def validate_range(self) -> UpgradeHold:
        if self.stop_date < self.start_date:
            raise ValueError("hold stopDate cannot precede startDate")
        return self

    def contains(self, day: date) -> bool:
        return self.start_date <= day <= self.stop_date


class UpgradeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hostname: str = Field(min_length=1)
    holds: tuple[UpgradeHold, ...] = ()

    @classmethod
    def load(cls, path: Path) -> UpgradeConfig:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def active_hold(self, day: date) -> UpgradeHold | None:
        return next((hold for hold in self.holds if hold.contains(day)), None)


class GuardConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guards: tuple[Annotated[tuple[str, ...], Field(min_length=1)], ...] = ()

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


class MaintenanceWindow(GuardConfig):
    start: time
    end: time
    weekday: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def validate_window(self) -> MaintenanceWindow:
        if self.start.tzinfo is not None or self.end.tzinfo is not None:
            raise ValueError("maintenance window must use local clock times")
        if self.start >= self.end:
            raise ValueError("maintenance window must start and end on the same day, in order")
        return self
