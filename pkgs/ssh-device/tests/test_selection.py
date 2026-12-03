from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from ssh_device import Device, Identity, device_path, libfido_path

DOCK = Identity(serial="100", public_key="ssh-ed25519 ZG9jaw== dock")
LAPTOP = Identity(serial="200", public_key="ssh-ed25519 bGFwdG9w laptop")


def test_device_paths_match_libfido2_format() -> None:
    assert libfido_path("4295545266", "darwin") == "DevSrvsID:4295545266"
    assert libfido_path("/dev/hidraw3", "linux") == "/dev/hidraw3"


@dataclass
class Connected:
    connected: Sequence[Device]

    def devices(self, *, verify_serial: str | None = None) -> Sequence[Device]:
        return self.connected


def test_requested_key_wins_over_preference() -> None:
    discovery = Connected([Device("100", "dock"), Device("200", "laptop")])
    assert device_path([DOCK, LAPTOP], LAPTOP.fingerprint, discovery) == "laptop"


def test_reconnection_resolves_new_path() -> None:
    discovery = Connected([Device("100", "old")])
    assert device_path([DOCK], DOCK.fingerprint, discovery) == "old"
    discovery.connected = [Device("100", "new")]
    assert device_path([DOCK], DOCK.fingerprint, discovery) == "new"


@pytest.mark.parametrize("devices", [[], [Device("100", "a"), Device("100", "b")]])
def test_missing_or_ambiguous_device_does_not_choose_another(devices: list[Device]) -> None:
    with pytest.raises(ValueError, match="Expected one connected"):
        device_path([DOCK], DOCK.fingerprint, Connected(devices))


def test_unknown_identity_preserves_default_discovery() -> None:
    assert device_path([DOCK], LAPTOP.fingerprint, Connected([])) == ""
