"""Run background SMART short tests together and verify fresh log entries."""

import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import AliasChoices, AliasPath, BaseModel, Field


class Device(BaseModel):
    name: str


class Scan(BaseModel):
    devices: list[Device]


class Entry(BaseModel):
    test: int = Field(
        validation_alias=AliasChoices(
            AliasPath("type", "value"), AliasPath("self_test_code", "value")
        )
    )
    status: int = Field(
        validation_alias=AliasChoices(
            AliasPath("status", "value"), AliasPath("self_test_result", "value")
        )
    )
    hours: int = Field(validation_alias=AliasChoices("lifetime_hours", "power_on_hours"))


Outcome = Literal["passed", "failed", "interrupted", "busy", "timeout", "error"]


class Report(BaseModel):
    serial_number: str = Field(min_length=1)
    protocol: str = Field(validation_alias=AliasPath("device", "protocol"))
    supported: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            AliasPath("ata_smart_data", "capabilities", "self_tests_supported"),
            AliasPath("nvme_optional_admin_commands", "self_test"),
        ),
    )
    operation: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            AliasPath("ata_smart_data", "self_test", "status", "value"),
            AliasPath("nvme_self_test_log", "current_self_test_operation", "value"),
        ),
    )
    entries: list[Entry] = Field(
        default_factory=list,
        validation_alias=AliasChoices(
            AliasPath("ata_smart_self_test_log", "standard", "table"),
            AliasPath("nvme_self_test_log", "table"),
        ),
    )

    @property
    def busy(self) -> bool:
        if self.operation is None:
            raise ValueError("missing current self-test status")
        if self.protocol == "ATA":
            return self.operation >> 4 == 15
        return self.operation != 0

    def result(self, previous: "Report") -> Outcome | None:
        if self.serial_number != previous.serial_number:
            raise ValueError("disk changed during self-test")
        # A short test can finish before the first poll. Compare the log, not
        # just the current status, which also reports success on an idle disk.
        if self.busy or not self.entries or self.entries == previous.entries:
            return None
        entry = self.entries[0]
        if entry.test != 1:
            return "interrupted"
        ata = self.protocol == "ATA"
        code = entry.status >> 4 if ata else entry.status
        if code == 0:
            return "passed"
        if code in ((1, 2) if ata else (1, 2, 3, 4, 8, 9)):
            return "interrupted"
        return "failed"


class Drives(Protocol):
    def scan(self) -> list[str]: ...
    def read(self, path: str) -> Report: ...
    def start(self, path: str) -> None: ...


class Smartctl:
    def query(self, *args: str) -> bytes:
        result = subprocess.run(
            ["smartctl", "-j", *args], check=False, stdout=subprocess.PIPE, timeout=10
        )
        # Bits 3-7 describe disk health and historical errors. Even a failing
        # disk can return a valid log, including the failure we need to report.
        if result.returncode < 0 or result.returncode & 7:
            raise ValueError(f"smartctl {args} exited with {result.returncode}")
        return result.stdout

    def scan(self) -> list[str]:
        return [device.name for device in Scan.model_validate_json(self.query("--scan")).devices]

    def read(self, path: str) -> Report:
        return Report.model_validate_json(self.query("-i", "-c", "-l", "selftest", path))

    def start(self, path: str) -> None:
        self.query("-t", "short", path)


class Clock(Protocol):
    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


@dataclass(frozen=True)
class Result:
    path: str
    serial: str
    outcome: Outcome
    seconds: float


ERRORS = (OSError, ValueError, subprocess.SubprocessError)


def run_tests(drives: Drives, clock: Clock) -> list[Result]:
    pending: dict[str, tuple[Report, float]] = {}
    results = []
    deadline = clock.monotonic() + 8 * 60
    for path in drives.scan():
        serial = ""
        try:
            before = drives.read(path)
            if not before.supported:
                continue
            serial = before.serial_number
            if before.busy:
                results.append(Result(path, serial, "busy", 0))
                continue
            started = clock.monotonic()
            drives.start(path)
            pending[path] = (before, started)
        except ERRORS as error:
            print(f"{path}: {error}", file=sys.stderr)
            results.append(Result(path, serial, "error", 0))

    while pending:
        clock.sleep(5)
        for path, (before, started) in list(pending.items()):
            try:
                outcome = drives.read(path).result(before)
            except ERRORS as error:
                print(f"{path}: {error}", file=sys.stderr)
                outcome = "error"
            now = clock.monotonic()
            if outcome is None and now < deadline:
                continue
            results.append(Result(path, before.serial_number, outcome or "timeout", now - started))
            del pending[path]
    return results


def main() -> int:
    try:
        results = run_tests(Smartctl(), time)
    except ERRORS as error:
        print(error, file=sys.stderr)
        return 1
    for result in results:
        print(f"{result.path}: {result.outcome} after {result.seconds:.0f}s")
    return int(not results or any(result.outcome != "passed" for result in results))
