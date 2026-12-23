from dataclasses import dataclass, field

import pytest
from storage_observability.smart import Report, run_tests


def ata(status=0, hours=1, operation=0, serial="disk"):
    return Report.model_validate(
        {
            "serial_number": serial,
            "device": {"protocol": "ATA"},
            "ata_smart_data": {
                "capabilities": {"self_tests_supported": True},
                "self_test": {"status": {"value": operation}},
            },
            "ata_smart_self_test_log": {
                "standard": {
                    "table": [
                        {
                            "type": {"value": 1},
                            "status": {"value": status},
                            "lifetime_hours": hours,
                        }
                    ]
                }
            },
        }
    )


def nvme(status=None):
    entries = (
        []
        if status is None
        else [
            {
                "self_test_code": {"value": 1},
                "self_test_result": {"value": status},
                "power_on_hours": 20,
            }
        ]
    )
    return Report.model_validate(
        {
            "serial_number": "flash",
            "device": {"protocol": "NVMe"},
            "nvme_optional_admin_commands": {"self_test": True},
            "nvme_self_test_log": {"current_self_test_operation": {"value": 0}, "table": entries},
        }
    )


@dataclass
class Disks:
    reports: dict[str, list[Report]]
    running: set[str] = field(default_factory=set)
    now: float = 0

    def scan(self):
        return list(self.reports)

    def read(self, path):
        reports = self.reports[path]
        if not reports:
            raise OSError("disconnected")
        return reports.pop(0) if len(reports) > 1 else reports[0]

    def start(self, path):
        self.running.add(path)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_background_tests_share_one_wait_and_isolate_errors():
    disks = Disks(
        {
            "hdd": [ata(), ata(operation=249), ata(hours=2)],
            "flash": [nvme(), nvme(7)],
            "busy": [ata(operation=245)],
            "missing": [],
            "unsupported": [ata().model_copy(update={"supported": False})],
        }
    )
    results = run_tests(disks, disks)
    assert disks.running == {"hdd", "flash"}
    assert {r.path: r.outcome for r in results} == {
        "hdd": "passed",
        "flash": "failed",
        "busy": "busy",
        "missing": "error",
    }
    assert max(r.seconds for r in results) == disks.now


@pytest.mark.parametrize(
    "before,after,outcome",
    [
        (ata(), ata(status=0x70), "failed"),
        (ata(), ata(status=0x20), "interrupted"),
        (ata(), ata(serial="replacement"), "error"),
        (ata(), ata(), "timeout"),
        (nvme(), nvme(0), "passed"),
        (nvme(), nvme(2), "interrupted"),
    ],
)
def test_outcomes(before, after, outcome):
    disks = Disks({"drive": [before, after]})
    (result,) = run_tests(disks, disks)
    assert result.outcome == outcome
    assert result.seconds <= 8 * 60
