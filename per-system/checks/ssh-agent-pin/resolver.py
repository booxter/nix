import sys
from pathlib import Path

from ssh_device import Device, run


class TestDevices:
    def devices(self) -> list[Device]:
        devices = [Device("200", "other")]
        if Path("connected").exists():
            devices.append(Device("100", "dock"))
        return devices


# Leave policy and device selection to the installed resolver.
sys.exit(run(["--identities", "identities.json", *sys.argv[1:]], TestDevices()))
