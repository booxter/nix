import sys

from ykman.hid import list_ctap_devices
from yubikit.core.fido import FidoConnection
from yubikit.support import read_info

from . import Device, libfido_path


def connected_devices() -> list[Device]:
    devices = []
    # Open each FIDO interface explicitly: list_all_devices silently skips
    # unreadable tokens, which would turn an access failure into "absent".
    for device in list_ctap_devices():
        with device.open_connection(FidoConnection) as connection:  # type: ignore[no-untyped-call]
            info = read_info(connection, device.pid)
        if info.serial is None:
            continue

        path = libfido_path(str(device.fingerprint), sys.platform)
        devices.append(Device(str(info.serial), path))
    return devices
