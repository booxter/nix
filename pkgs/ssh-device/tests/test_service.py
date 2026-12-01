import multiprocessing
import os
import signal
import stat
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from ssh_device import Device, YubikeyDiscovery
from ssh_device.service import SocketDiscovery, main, serve_request, standalone_listener
from test_selection import Connected


def test_each_client_gets_current_devices_and_errors(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    def unreadable() -> list[Device]:
        raise PermissionError("token is busy")

    path = tmp_path_factory.mktemp("usb") / "sock"
    usb = Connected([Device("100", "dock")])
    client = SocketDiscovery(path, lambda: [Device("300", "fallback")])
    with standalone_listener(path) as listener, ThreadPoolExecutor(max_workers=1) as worker:
        listener.settimeout(5)
        for devices in ([Device("100", "dock")], [], [Device("200", "laptop")]):
            usb.connected = devices
            request = worker.submit(serve_request, listener, usb.devices)
            assert client.devices() == devices
            request.result()

        request = worker.submit(serve_request, listener, unreadable)
        with pytest.raises(OSError, match="token is busy"):
            client.devices()
        request.result()

    assert client.devices() == [Device("300", "fallback")]


def test_foreground_service_lifecycle(tmp_path_factory: pytest.TempPathFactory) -> None:
    home = tmp_path_factory.mktemp("home")
    ssh_dir = home / ".ssh"
    ssh_dir.mkdir(mode=0o700)
    path = ssh_dir / "ssh-device.sock"
    server = multiprocessing.get_context("spawn").Process(
        target=main, args=(["--socket", str(path)],)
    )
    server.start()
    try:
        deadline = time.monotonic() + 5
        while not path.exists():
            assert server.is_alive()
            assert time.monotonic() < deadline
            time.sleep(0.01)
        # In a build sandbox direct discovery can either find no USB devices
        # or report a permission error. The service must preserve that outcome.
        client = SocketDiscovery(path, lambda: pytest.fail("service was unreachable"))
        try:
            expected = YubikeyDiscovery().devices()
        except OSError:
            with pytest.raises(OSError):
                client.devices()
        else:
            assert set(client.devices()) == set(expected)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert server.pid is not None
        os.kill(server.pid, signal.SIGINT)
        server.join(5)
        assert server.exitcode == 0
    finally:
        if server.is_alive():
            server.kill()
            server.join(5)
    assert not path.exists()
