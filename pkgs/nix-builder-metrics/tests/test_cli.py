from __future__ import annotations

from pathlib import Path

import pytest
from nix_builder_metrics.cli import main
from nix_builder_metrics.model import MetricsError, Sample


class FakeSource:
    def __init__(self, sample: Sample | MetricsError) -> None:
        self._sample = sample

    def sample(self) -> Sample:
        if isinstance(self._sample, MetricsError):
            raise self._sample
        return self._sample


def test_main_writes_successful_sample(tmp_path: Path) -> None:
    output = tmp_path / "metrics.prom"

    result = main(
        ["--configured-slots", "4", "--ps", "/bin/ps", "--output-file", str(output)],
        source=FakeSource(Sample(2, 3, 4.5, 1024)),
    )

    assert result == 0
    assert "host_observability_nix_builder_collect_success 1.0" in output.read_text()
    assert "host_observability_nix_builder_active_slots 2.0" in output.read_text()


def test_main_writes_failed_sample_and_reports_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "metrics.prom"

    result = main(
        ["--configured-slots", "2", "--ps", "/bin/ps", "--output-file", str(output)],
        source=FakeSource(MetricsError("process collection failed")),
    )

    assert result == 1
    assert "host_observability_nix_builder_collect_success 0.0" in output.read_text()
    assert "process collection failed" in capsys.readouterr().err
