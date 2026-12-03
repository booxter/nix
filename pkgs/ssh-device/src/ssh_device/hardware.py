import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from ykman.hid import list_ctap_devices
from ykman.hid.fido import CtapYubiKeyDevice
from yubikit.core.fido import FidoConnection
from yubikit.support import read_info

from . import Device, libfido_path


@dataclass(frozen=True)
class HidInterface:
    path: str
    read_serial: Callable[[], str | None]


def read_serial(device: CtapYubiKeyDevice) -> str | None:
    with device.open_connection(FidoConnection) as connection:  # type: ignore[no-untyped-call]
        serial = read_info(connection, device.pid).serial
    return str(serial) if serial is not None else None


def hid_interfaces() -> Iterator[HidInterface]:
    for device in list_ctap_devices():
        path = libfido_path(str(device.fingerprint), sys.platform)
        yield HidInterface(path, partial(read_serial, device))


@dataclass
class HardwareDiscovery:
    interfaces: Callable[[], Iterable[HidInterface]] = hid_interfaces
    hidraw_class: Path | None = Path("/sys/class/hidraw") if sys.platform == "linux" else None
    _serials: dict[str, str] = field(default_factory=dict, init=False)

    def _attachment_id(self, path: str) -> str:
        if self.hidraw_class is None:
            # The macOS path contains the IOKit registry entry ID.
            return path
        # Linux recycles /dev/hidrawN. Its sysfs link names the kernel HID instance.
        return str((self.hidraw_class / Path(path).name).readlink())

    def devices(self, *, verify_serial: str | None = None) -> list[Device]:
        # Keep only attachments successfully identified in this enumeration.
        previous = self._serials
        self._serials = {}
        devices = []
        for interface in self.interfaces():
            attachment = self._attachment_id(interface.path)
            serial = previous.get(attachment)
            if serial is None or serial == verify_serial:
                serial = interface.read_serial()
                if self._attachment_id(interface.path) != attachment:
                    raise OSError(f"YubiKey changed while reading {interface.path}")

            # YubiKit can return no serial for a busy key. Retry it on the next lookup.
            if serial is not None:
                self._serials[attachment] = serial
                devices.append(Device(serial, interface.path))
        return devices
