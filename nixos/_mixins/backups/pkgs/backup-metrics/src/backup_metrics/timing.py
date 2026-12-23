from dataclasses import dataclass
from pathlib import Path

from atomic_file_writes import write_text_atomic
from prometheus_client import CollectorRegistry, Gauge

from .metrics import write_registry


@dataclass(frozen=True)
class Timing:
    job: str
    runtime: Path
    state: Path

    def start(self, timestamp: float, monotonic: float) -> None:
        write_text_atomic(self.runtime / "start", str(monotonic), mode=0o600)
        registry = CollectorRegistry()
        self._gauge(
            registry,
            "running_start_timestamp_seconds",
            "Unix start time of a running backup pipeline.",
            timestamp,
        )
        write_registry(self.runtime / "timing.prom", registry)

    def finish(self, timestamp: float, monotonic: float) -> None:
        start = float((self.runtime / "start").read_text(encoding="utf-8"))
        registry = CollectorRegistry()
        self._gauge(
            registry,
            "last_duration_seconds",
            "Elapsed time of the last backup pipeline, including preparation.",
            monotonic - start,
        )
        self._gauge(
            registry,
            "last_finish_timestamp_seconds",
            "Unix finish time of the last backup pipeline.",
            timestamp,
        )
        try:
            write_registry(self.state / "timing.prom", registry)
        finally:
            (self.runtime / "timing.prom").unlink(missing_ok=True)
            (self.runtime / "start").unlink(missing_ok=True)

    def _gauge(
        self, registry: CollectorRegistry, suffix: str, description: str, value: float
    ) -> None:
        gauge = Gauge(
            f"nixos_maintenance_{suffix}", description, ["maintenance_job"], registry=registry
        )
        gauge.labels(self.job).set(value)
