import os
from dataclasses import dataclass
from pathlib import Path

import pytest
from storage_observability.scrub import ScrubExporter

from .metrics import text_samples, value

UUID = "df4c7e89-ddad-4049-bb14-a8db55e8f377"
PREFIX = "host_observability_btrfs_scrub_"


@dataclass
class Fixture:
    state: str
    corrected: int = 0
    uncorrectable: int = 0
    unverified: int = 0
    uuid: str = UUID

    def status(self, mount: str, option: str) -> str:
        if self.state == "unreadable":
            raise OSError(mount)
        header = f"UUID: {self.uuid}\n"
        if option == "--raw":
            return header + "Total to scrub: 1024\n"
        state = "no stats available" if self.state == "never" else f"Status: {self.state}"
        return (
            header
            + f"""{state}
        data_bytes_scrubbed: 400
        tree_bytes_scrubbed: 12
        corrected_errors: {self.corrected}
        uncorrectable_errors: {self.uncorrectable}
        unverified_errors: {self.unverified}
        """
        )


def test_completion_survives_polling_resume_and_restart(tmp_path: Path) -> None:
    output = tmp_path / "scrub.prom"
    record = tmp_path / f"scrub.status.{UUID}"
    record.touch()
    os.utime(record, (800, 800))

    for state in ("finished", "finished", "running", "aborted", "interrupted"):
        if state == "running":
            os.utime(record, (950, 950))
        ScrubExporter(Fixture(state, corrected=1), tmp_path).run(["/"], output, 1000)
        metrics = text_samples(output.read_text())
        assert value(metrics, PREFIX + "status", mountpoint="/", status=state) == 1
        assert value(metrics, PREFIX + "last_success_timestamp_seconds") == 800
        assert value(metrics, PREFIX + "bytes_scrubbed") == 412
        assert value(metrics, PREFIX + "bytes_to_scrub") == 1024
        assert value(metrics, PREFIX + "errors", type="corrected") == 1

    replacement = Fixture("never", uuid="719c5489-7a0a-43ad-b985-f918debbad86")
    ScrubExporter(replacement, tmp_path).run(["/"], output, 2000)
    metrics = text_samples(output.read_text())
    assert value(metrics, PREFIX + "last_success_timestamp_seconds") == 0
    assert value(metrics, PREFIX + "monitored_since_timestamp_seconds") == 2000


@pytest.mark.parametrize(
    "state", [Fixture("finished", uncorrectable=2), Fixture("finished", unverified=1)]
)
def test_failed_scrub_does_not_record_success(tmp_path: Path, state: Fixture) -> None:
    output = tmp_path / "scrub.prom"
    ScrubExporter(state, tmp_path).run(["/bulk"], output, 1234)
    metrics = text_samples(output.read_text())
    assert value(metrics, PREFIX + "errors", type="uncorrectable") == state.uncorrectable
    assert value(metrics, PREFIX + "errors", type="unverified") == state.unverified
    assert value(metrics, PREFIX + "last_success_timestamp_seconds") == 0


def test_failed_collection_preserves_previous_sample(tmp_path: Path) -> None:
    output = tmp_path / "scrub.prom"
    ScrubExporter(Fixture("running")).run(["/"], output, 123)
    with pytest.raises(OSError):
        ScrubExporter(Fixture("unreadable")).run(["/"], output, 456)
    with pytest.raises(ValueError):
        ScrubExporter(Fixture("unknown")).run(["/"], output, 789)
    assert value(text_samples(output.read_text()), PREFIX + "collected_timestamp_seconds") == 123
