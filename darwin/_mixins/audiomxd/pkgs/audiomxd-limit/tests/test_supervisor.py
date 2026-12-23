from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event

import psutil
import pytest
from audiomxd_limit import TARGET, Mac, Supervisor


class Clock(Event):
    def wait(self, timeout: float | None = None) -> bool:
        return self.is_set()


@dataclass
class Audio:
    readings: Iterator[float]
    pid: int = 123
    started: float = 100
    path: str = TARGET
    running: bool = True
    stopped: bool = False

    def create_time(self) -> float:
        return self.started

    def exe(self) -> str:
        return self.path

    def is_running(self) -> bool:
        return self.running

    def cpu_percent(self) -> float:
        return next(self.readings)

    def resume(self) -> None:
        self.stopped = False


class Machine:
    def __init__(self, *readings: float) -> None:
        self.target = Audio(iter([0, *readings]))
        self.console = False
        self.limited = False
        self.active = False
        self.exit_status: int | None = None

    def logged_in(self) -> bool:
        return self.console

    def audio(self) -> Audio | None:
        return self.target if self.target.running else None

    def process(self, pid: int) -> Audio:
        if pid != self.target.pid or not self.target.running:
            raise psutil.NoSuchProcess(pid)
        return self.target

    @contextmanager
    def limit(self, pid: int) -> Iterator[Machine]:
        self.process(pid).stopped = True
        self.limited = self.active = True
        try:
            yield self
        finally:
            self.active = False

    def wait(self, timeout: float) -> int:
        if self.exit_status is not None:
            return self.exit_status
        raise subprocess.TimeoutExpired("limiter", timeout)


def test_leave_healthy_or_interactive_audio_alone(tmp_path: Path) -> None:
    machine = Machine(5)
    supervisor = Supervisor(machine, tmp_path / "marker", Clock())
    supervisor.check_audio()
    machine.console = True
    supervisor.check_audio()
    machine.console = False
    machine.target.running = False
    supervisor.check_audio()
    assert not machine.limited


@pytest.mark.parametrize("status", [0, -9])
def test_release_after_limiter_exit(tmp_path: Path, status: int) -> None:
    machine = Machine(75)
    machine.exit_status = status
    supervisor = Supervisor(machine, tmp_path / "marker", Clock())
    supervisor.check_audio()
    assert machine.limited
    assert not machine.target.stopped
    assert not supervisor.marker.exists()


def test_brief_pause_does_not_end_limit(tmp_path: Path) -> None:
    machine = Machine(75, 0, 0, 3, 0, 0, 0)
    Supervisor(machine, tmp_path / "marker", Clock()).check_audio()
    assert machine.limited
    assert not machine.active
    assert not machine.target.stopped
    assert not list(machine.target.readings)


def test_login_releases_audio(tmp_path: Path) -> None:
    machine = Machine(75)

    def readings() -> Iterator[float]:
        yield 0
        yield 75
        machine.console = True
        yield 3

    machine.target.readings = readings()
    Supervisor(machine, tmp_path / "marker", Clock()).check_audio()
    assert machine.limited
    assert not machine.active
    assert not machine.target.stopped


@pytest.mark.parametrize(
    "started,path,resumed", [(100, TARGET, True), (99, TARGET, False), (100, "/other", False)]
)
def test_restart_only_resumes_our_process(
    tmp_path: Path, started: int, path: str, resumed: bool
) -> None:
    machine = Machine()
    machine.target.stopped = True
    machine.target.path = path
    marker = tmp_path / "marker"
    marker.write_text(f"123 {started}")
    Supervisor(machine, marker, Clock()).run("26.5")
    assert machine.target.stopped is not resumed
    assert not marker.exists()
    assert not machine.limited


def test_shutdown_during_sampling_never_stops_audio(tmp_path: Path) -> None:
    class Shutdown(Event):
        def wait(self, timeout: float | None = None) -> bool:
            self.set()
            return True

    machine = Machine(75)
    Supervisor(machine, tmp_path / "marker", Shutdown()).run("27.3.0")
    assert not machine.limited


def test_shutdown_while_limiting_releases_audio(tmp_path: Path) -> None:
    stopping = Clock()
    machine = Machine()

    def readings() -> Iterator[float]:
        yield 0
        yield 75
        stopping.set()
        yield 3

    machine.target.readings = readings()
    Supervisor(machine, tmp_path / "marker", stopping).run("27.3.0")
    assert machine.limited
    assert not machine.active
    assert not machine.target.stopped


def test_lookup_uses_live_process_identity() -> None:
    current = Mac().process(os.getpid())
    assert current.is_running()
    assert current.create_time() > 0
