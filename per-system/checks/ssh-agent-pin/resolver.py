from collections.abc import Iterator
from pathlib import Path

from ssh_device.hardware import HardwareDiscovery, HidInterface
from ssh_device.service import serve_request, standalone_listener

usb = Path("usb")


def interfaces() -> Iterator[HidInterface]:
    if Path("stop-service").exists():
        # Simulate the service exiting after accepting a lookup.
        raise SystemExit(0)
    for slot in usb.iterdir():
        if slot.is_symlink():
            yield HidInterface(slot.name, slot.read_text)


discovery = HardwareDiscovery(interfaces, hidraw_class=usb)
with standalone_listener(Path("test-ssh/ssh-device-query.sock")) as listener:
    while True:
        serve_request(listener, discovery, Path("identities.json"))
