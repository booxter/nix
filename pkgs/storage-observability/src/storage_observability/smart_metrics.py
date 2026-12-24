"""Keep short test results by serial and publish them under current device names."""

import argparse
import sys
import time
from pathlib import Path

from atomic_file_writes import write_text_atomic
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from pydantic import BaseModel, TypeAdapter

from .smart import ERRORS, Drives, Outcome, Result, Smartctl, run_tests

STATE = Path("/var/lib/smart-test/results.json")


class History(BaseModel):
    outcome: Outcome
    seconds: float
    last_success: float = 0


def load[T](path: Path, adapter: TypeAdapter[dict[str, T]]) -> dict[str, T]:
    try:
        return adapter.validate_json(path.read_bytes())
    except FileNotFoundError:
        return {}


histories = TypeAdapter(dict[str, History])
first_seen = TypeAdapter(dict[str, float])


def save_results(path: Path, results: list[Result], now: float) -> None:
    previous = load(path, histories)
    for result in results:
        if not result.serial:
            continue
        history = History(outcome=result.outcome, seconds=result.seconds)
        if result.outcome == "passed":
            history.last_success = now
        elif result.serial in previous:
            history.last_success = previous[result.serial].last_success
        previous[result.serial] = history
    write_text_atomic(path, histories.dump_json(previous).decode())


def export(drives: Drives, path: Path, output: Path, now: float) -> None:
    previous = load(path, histories)
    # First observation starts the grace period even if the timer never fires.
    since_path = output.with_suffix(".json")
    since = load(since_path, first_seen)
    registry = CollectorRegistry()

    def gauge(name: str, help_text: str, *labels: str) -> Gauge:
        return Gauge(
            f"host_observability_smart_test_{name}",
            help_text,
            ("device", "serial", *labels),
            registry=registry,
        )

    outcome = gauge("result", "Last scheduled short test outcome.", "outcome")
    duration = gauge("duration_seconds", "Elapsed time until the last result was observed.")
    success = gauge(
        "last_success_timestamp_seconds", "Last successful short test, zero if unknown."
    )
    monitored = gauge("monitored_since_timestamp_seconds", "First observation of this drive.")
    for device in drives.scan():
        report = drives.read(device)
        if not report.supported:
            continue
        serial = report.serial_number
        labels = (Path(device).name, serial)
        history = previous.get(serial)
        monitored.labels(*labels).set(since.setdefault(serial, now))
        success.labels(*labels).set(history.last_success if history else 0)
        outcome.labels(*labels, history.outcome if history else "never").set(1)
        if history:
            duration.labels(*labels).set(history.seconds)

    write_text_atomic(since_path, first_seen.dump_json(since).decode())
    write_text_atomic(output, generate_latest(registry).decode(), mode=0o644)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SMART short tests or export saved results.")
    parser.add_argument("--export", type=Path, help="Only refresh metrics at this path")
    args = parser.parse_args()
    drives = Smartctl()
    try:
        if args.export:
            export(drives, STATE, args.export, time.time())
            return 0
        results = run_tests(drives, time)
        for result in results:
            print(f"{result.path}: {result.outcome} after {result.seconds:.0f}s")
        save_results(STATE, results, time.time())
        return int(not results or any(result.outcome != "passed" for result in results))
    except ERRORS as error:
        print(error, file=sys.stderr)
        return 1
