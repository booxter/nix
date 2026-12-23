from __future__ import annotations

import platform
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from pathlib import Path
from threading import Event
from typing import Protocol

import psutil
from atomic_file_writes import write_text_atomic

TARGET = "/usr/libexec/audiomxd"
HIGH_CPU = 30
LIMIT = 3


class Process(Protocol):
    @property
    def pid(self) -> int: ...
    def create_time(self) -> float: ...
    def exe(self) -> str: ...
    def is_running(self) -> bool: ...
    def cpu_percent(self) -> float: ...
    def resume(self) -> None: ...


class Limiter(Protocol):
    def wait(self, timeout: float) -> int: ...


class Host(Protocol):
    def logged_in(self) -> bool: ...
    def audio(self) -> Process | None: ...
    def process(self, pid: int) -> Process: ...
    def limit(self, pid: int) -> AbstractContextManager[Limiter]: ...


class Mac:
    def logged_in(self) -> bool:
        return Path("/dev/console").stat().st_uid != 0

    def audio(self) -> psutil.Process | None:
        for process in psutil.process_iter(["name"]):
            if process.info["name"] == "audiomxd" and process.exe() == TARGET:
                return process
        return None

    def process(self, pid: int) -> psutil.Process:
        return psutil.Process(pid)

    @contextmanager
    def limit(self, pid: int) -> Iterator[Limiter]:
        with subprocess.Popen(["cpulimit", "-p", str(pid), "-l", str(LIMIT)]) as child:
            try:
                yield child
            finally:
                child.terminate()


class Supervisor:
    def __init__(self, host: Host, marker: Path, stopping: Event) -> None:
        self.host = host
        self.marker = marker
        self.stopping = stopping

    def recover(self) -> None:
        # launchd kills the job's children when the supervisor dies. SIGKILL
        # can leave audiomxd stopped, and the PID may since have been reused.
        if not self.marker.exists():
            return

        pid, started = self.marker.read_text().split()
        with suppress(psutil.NoSuchProcess):
            target = self.host.process(int(pid))
            if target.create_time() == float(started) and target.exe() == TARGET:
                target.resume()
        self.marker.unlink()

    def monitor(self, child: Limiter, target: Process) -> None:
        quiet_samples = 0
        while not self.stopping.is_set() and not self.host.logged_in():
            try:
                status = child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                # A late SIGCONT can make a busy daemon look briefly idle.
                quiet_samples = quiet_samples + 1 if target.cpu_percent() < 1 else 0
                if quiet_samples >= 3:
                    return
            else:
                if status:
                    print(f"cpulimit exited with status {status}", file=sys.stderr)
                return

    def check_audio(self) -> None:
        if self.host.logged_in():
            return
        target = self.host.audio()
        if target is None:
            return

        # The first reading starts the CPU measurement interval.
        target.cpu_percent()
        if self.stopping.wait(10) or self.host.logged_in() or not target.is_running():
            return
        if target.cpu_percent() < HIGH_CPU:
            return

        write_text_atomic(self.marker, f"{target.pid} {target.create_time()}")
        try:
            with self.host.limit(target.pid) as child:
                self.monitor(child, target)
        finally:
            self.recover()

    def run(self, macos_version: str) -> None:
        self.recover()
        if not macos_version.startswith("27."):
            return

        while not self.stopping.is_set():
            with suppress(psutil.NoSuchProcess):
                self.check_audio()
            self.stopping.wait(5)


def main() -> None:
    supervisor = Supervisor(Mac(), Path("/var/run/audiomxd-limit"), Event())
    signal.signal(signal.SIGTERM, lambda *_: supervisor.stopping.set())
    supervisor.run(platform.mac_ver()[0])
