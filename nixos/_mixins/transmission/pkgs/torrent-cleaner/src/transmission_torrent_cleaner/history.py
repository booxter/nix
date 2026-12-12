"""Bounded upload observations, stored locally rather than in monitoring metrics."""

import os
import tempfile
from itertools import pairwise
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from transmission_common.policy import ActivityPolicy

HOUR_SECONDS = 3600


class HistoryError(ValueError):
    pass


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    timestamp: float = Field(allow_inf_nan=False)
    seconds_seeding: int = Field(ge=0)
    uploaded_bytes: int = Field(ge=0)


class TorrentHistory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    completed_at: int
    samples: list[Sample]
    last_observation: Sample
    # Samples include this credit for bytes lost from Transmission's counter.
    upload_credit: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_observations(self) -> "TorrentHistory":
        if not self.samples:
            raise ValueError("history must contain a sample")
        if self.upload_credit > self.last_observation.uploaded_bytes:
            raise ValueError("upload credit exceeds observed bytes")
        observations = [*self.samples, self.last_observation]
        for previous, current in pairwise(observations):
            if (
                current.timestamp < previous.timestamp
                or current.seconds_seeding < previous.seconds_seeding
                or current.uploaded_bytes < previous.uploaded_bytes
            ):
                raise ValueError("history observations must be monotonic")
        return self


class UploadHistory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    torrents: dict[str, TorrentHistory] = Field(default_factory=dict)


class HistoryStore(Protocol):
    def load(self) -> UploadHistory: ...

    def save(self, history: UploadHistory) -> None: ...


class FileHistoryStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> UploadHistory:
        try:
            return UploadHistory.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return UploadHistory()
        except ValidationError as exc:
            raise HistoryError("invalid upload history; cleanup skipped") from exc

    def save(self, history: UploadHistory) -> None:
        # Atomic replacement prevents a crash from leaving partial history behind.
        descriptor, name = tempfile.mkstemp(dir=self.path.parent, prefix=".upload-history-")
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "w") as stream:
                stream.write(history.model_dump_json())
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)


def counter_continues(previous: int, current: int, tolerance: float) -> bool:
    # Falling all the way to zero is a reset even for a small counter.
    return current >= previous or (current > 0 and previous - current <= tolerance)


def can_continue(
    previous: TorrentHistory, completed_at: int, current: Sample, activity: ActivityPolicy
) -> bool:
    latest = previous.last_observation
    previous_bytes = latest.uploaded_bytes - previous.upload_credit
    # Allow one sampling interval of lost seeding time or uploads at the
    # policy threshold.
    upload_tolerance = activity.minimum_upload_bytes_per_second * HOUR_SECONDS
    return (
        previous.completed_at == completed_at
        and 0 <= current.timestamp - latest.timestamp <= 2 * HOUR_SECONDS
        and counter_continues(latest.seconds_seeding, current.seconds_seeding, HOUR_SECONDS)
        and counter_continues(previous_bytes, current.uploaded_bytes, upload_tolerance)
    )


def observe_upload(
    previous: TorrentHistory | None,
    *,
    completed_at: int,
    seconds_seeding: int,
    uploaded_bytes: int,
    now: float,
    activity: ActivityPolicy,
) -> tuple[TorrentHistory, float | None]:
    window_seconds = activity.window_days * 24 * HOUR_SECONDS
    sample = Sample(timestamp=now, seconds_seeding=seconds_seeding, uploaded_bytes=uploaded_bytes)
    samples: list[Sample] = []
    credit = 0
    rollback = False
    if previous is not None and can_continue(previous, completed_at, sample, activity):
        samples = previous.samples
        latest = previous.last_observation
        # Count new uploads immediately, but never count the same seeding
        # seconds twice. Withhold the rate until the counters stabilize.
        credit = max(previous.upload_credit, latest.uploaded_bytes - uploaded_bytes)
        rollback = seconds_seeding < latest.seconds_seeding or credit > previous.upload_credit
        sample = Sample(
            timestamp=now,
            seconds_seeding=max(seconds_seeding, latest.seconds_seeding),
            uploaded_bytes=uploaded_bytes + credit,
        )

    # Transmission holds the seeding counter steady while a torrent is paused.
    cutoff = sample.seconds_seeding - window_seconds
    older = [entry for entry in samples if entry.seconds_seeding <= cutoff]
    baseline = older[-1] if older else None
    rate = None
    if baseline is not None and not rollback:
        # Include the boundary hour's bytes but not its extra time. This upper
        # estimate protects uploaders at the threshold between hourly samples.
        rate = (sample.uploaded_bytes - baseline.uploaded_bytes) / window_seconds

    # Keep samples an hour of seeding apart and the last one before the window.
    # Track the latest observation even when the torrent stays paused.
    retained = [entry for entry in samples if entry.seconds_seeding > cutoff]
    if baseline is not None:
        retained.insert(0, baseline)
    if not retained or sample.seconds_seeding - retained[-1].seconds_seeding >= HOUR_SECONDS:
        retained.append(sample)
    return TorrentHistory(
        completed_at=completed_at, samples=retained, last_observation=sample, upload_credit=credit
    ), rate
