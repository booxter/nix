import sys
from pathlib import Path

from ssh_device import Device, run
from ssh_device.service import serve_request, standalone_listener


class TestDevices:
    def __init__(self, marker: str) -> None:
        self.marker = Path(marker)

    def devices(self) -> list[Device]:
        if self.marker.name == "service-connected" and Path("stop-service").exists():
            # Simulate the service exiting after accepting a lookup.
            raise SystemExit(0)
        devices = [Device("200", "other")]
        if self.marker.exists():
            devices.append(Device("100", "dock"))
        return devices


if sys.argv[1:] == ["serve"]:
    with standalone_listener(Path("test-ssh/ssh-device-query.sock")) as listener:
        while True:
            serve_request(listener, TestDevices("service-connected"), Path("identities.json"))
else:
    sys.exit(run(["--identities", "identities.json", *sys.argv[1:]], TestDevices("connected")))
