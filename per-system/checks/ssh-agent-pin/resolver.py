from pathlib import Path

from ssh_device import Device
from ssh_device.service import serve_request, standalone_listener


class TestDevices:
    def devices(self) -> list[Device]:
        if Path("stop-service").exists():
            # Simulate the service exiting after accepting a lookup.
            raise SystemExit(0)
        devices = [Device("200", "other")]
        if Path("connected").exists():
            serial = "300" if Path("replacement").exists() else "100"
            devices.append(Device(serial, "dock"))
        return devices


with standalone_listener(Path("test-ssh/ssh-device-query.sock")) as listener:
    while True:
        serve_request(listener, TestDevices(), Path("identities.json"))
