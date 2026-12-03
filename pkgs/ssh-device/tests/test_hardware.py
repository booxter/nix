from dataclasses import dataclass, replace
from pathlib import Path

import msgspec
import pytest
from ssh_device import Device
from ssh_device.hardware import HardwareDiscovery, HidInterface
from ssh_device.service import query
from test_selection import DOCK, LAPTOP


@dataclass
class Token:
    serial: str | None
    reads: int = 0

    def read_serial(self) -> str | None:
        self.reads += 1
        return self.serial


def test_warm_queries_reuse_known_serials_and_verify_the_signer(tmp_path: Path) -> None:
    manifest = tmp_path / "identities.json"
    manifest.write_bytes(msgspec.json.encode([replace(DOCK, pin_first=True)]))
    dock, laptop, newcomer = Token(DOCK.serial), Token(LAPTOP.serial), Token(None)
    interfaces = [
        HidInterface("DevSrvsID:11", dock.read_serial),
        HidInterface("DevSrvsID:22", laptop.read_serial),
    ]
    discovery = HardwareDiscovery(lambda: interfaces, hidraw_class=None)
    pin_first = f"pin-first {DOCK.fingerprint}\n".encode()
    sign = f"device {DOCK.fingerprint}\n".encode()

    assert discovery.devices() == [
        Device(DOCK.serial, "DevSrvsID:11"),
        Device(LAPTOP.serial, "DevSrvsID:22"),
    ]
    interfaces.append(HidInterface("DevSrvsID:33", newcomer.read_serial))
    assert query(pin_first, discovery, manifest) == b"DevSrvsID:11"
    assert (dock.reads, laptop.reads, newcomer.reads) == (1, 1, 1)
    newcomer.serial = "300"
    assert Device("300", "DevSrvsID:33") in discovery.devices()
    assert query(sign, discovery, manifest) == b"DevSrvsID:11"
    assert (dock.reads, laptop.reads, newcomer.reads) == (2, 1, 2)


def test_signer_recovers_after_an_unreadable_serial_without_replugging(tmp_path: Path) -> None:
    manifest = tmp_path / "identities.json"
    manifest.write_bytes(msgspec.json.encode([replace(DOCK, pin_first=True)]))
    dock = Token(DOCK.serial)
    interface = HidInterface("DevSrvsID:11", dock.read_serial)
    discovery = HardwareDiscovery(lambda: [interface], hidraw_class=None)
    pin_first = f"pin-first {DOCK.fingerprint}\n".encode()
    sign = f"device {DOCK.fingerprint}\n".encode()

    assert query(pin_first, discovery, manifest) == b"DevSrvsID:11"
    dock.serial = None
    with pytest.raises(ValueError, match="Expected one connected"):
        query(sign, discovery, manifest)
    with pytest.raises(ValueError, match="Expected one connected"):
        query(pin_first, discovery, manifest)

    dock.serial = DOCK.serial
    assert query(pin_first, discovery, manifest) == b"DevSrvsID:11"
    assert query(sign, discovery, manifest) == b"DevSrvsID:11"


def test_hidraw_replacement_between_queries(tmp_path: Path) -> None:
    manifest = tmp_path / "identities.json"
    manifest.write_bytes(
        msgspec.json.encode([replace(key, pin_first=True) for key in (DOCK, LAPTOP)])
    )
    slot = tmp_path / "hidraw3"
    dock = tmp_path / "0003:1050:0407.000A"
    laptop = tmp_path / "0003:1050:0407.000B"
    dock.write_text(DOCK.serial)
    laptop.write_text(LAPTOP.serial)
    slot.symlink_to(dock)
    interface = HidInterface("/dev/hidraw3", slot.read_text)
    discovery = HardwareDiscovery(lambda: [interface], hidraw_class=tmp_path)

    assert query(f"pin-first {DOCK.fingerprint}\n".encode(), discovery, manifest) == b"/dev/hidraw3"
    slot.unlink()
    slot.symlink_to(laptop)
    with pytest.raises(ValueError, match="Expected one connected"):
        query(f"pin-first {DOCK.fingerprint}\n".encode(), discovery, manifest)
    assert discovery.devices() == [Device(LAPTOP.serial, "/dev/hidraw3")]
    assert query(f"device {LAPTOP.fingerprint}\n".encode(), discovery, manifest) == b"/dev/hidraw3"


def test_hidraw_replacement_during_metadata_read(tmp_path: Path) -> None:
    slot = tmp_path / "hidraw3"
    slot.symlink_to("first")

    def read_serial() -> str:
        if slot.readlink() == Path("first"):
            slot.unlink()
            slot.symlink_to("second")
            return DOCK.serial
        return LAPTOP.serial

    interface = HidInterface("/dev/hidraw3", read_serial)
    discovery = HardwareDiscovery(lambda: [interface], hidraw_class=tmp_path)
    with pytest.raises(OSError, match="changed while reading"):
        discovery.devices()
    assert discovery.devices() == [Device(LAPTOP.serial, "/dev/hidraw3")]
