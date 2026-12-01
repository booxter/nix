import multiprocessing
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import msgspec
import pytest
from ssh_device import Device, YubikeyDiscovery
from ssh_device.service import SocketDiscovery, main, serve_request, standalone_listener
from test_selection import DOCK, LAPTOP, Connected


def test_signing_queries_see_current_policy_and_devices(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    tmp_path = tmp_path_factory.mktemp("query")
    manifest = tmp_path / "inventory.json"
    manifest.write_bytes(msgspec.json.encode([replace(DOCK, pin_first=True), LAPTOP]))
    usb = Connected([Device(DOCK.serial, "dock")])
    path = tmp_path / "sock"
    with standalone_listener(path) as server, ThreadPoolExecutor(max_workers=1) as worker:
        server.settimeout(5)

        def ask(command: str) -> bytes:
            request = worker.submit(serve_request, server, usb, manifest)
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(5)
                client.connect(str(path))
                client.sendall(command.encode() + b"\n")
                with client.makefile("rb") as stream:
                    reply = stream.read()
            request.result()
            return reply

        assert ask(f"pin-first {DOCK.fingerprint}") == b"+dock\n"
        assert ask(f"pin-first {LAPTOP.fingerprint}") == b"+\n"
        usb.connected = []
        assert ask(f"device {DOCK.fingerprint}").startswith(b"-")
        usb.connected = [Device(DOCK.serial, "reconnected")]
        assert ask(f"device {DOCK.fingerprint}") == b"+reconnected\n"
        manifest.write_bytes(msgspec.json.encode([DOCK]))
        assert ask(f"pin-first {DOCK.fingerprint}") == b"+\n"
        assert ask("bad request").startswith(b"-")


def test_each_client_gets_current_devices_and_errors(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    class Unreadable:
        def devices(self) -> list[Device]:
            raise PermissionError("token is busy")

    path = tmp_path_factory.mktemp("usb") / "sock"
    usb = Connected([Device("100", "dock")])
    client = SocketDiscovery(path, lambda: [Device("300", "fallback")])
    with standalone_listener(path) as listener, ThreadPoolExecutor(max_workers=1) as worker:
        listener.settimeout(5)
        for devices in ([Device("100", "dock")], [], [Device("200", "laptop")]):
            usb.connected = devices
            request = worker.submit(serve_request, listener, usb)
            assert client.devices() == devices
            request.result()

        request = worker.submit(serve_request, listener, Unreadable())
        with pytest.raises(OSError, match="token is busy"):
            client.devices()
        request.result()

    assert client.devices() == [Device("300", "fallback")]


def test_foreground_service_lifecycle(tmp_path_factory: pytest.TempPathFactory) -> None:
    home = tmp_path_factory.mktemp("home")
    ssh_dir = home / ".ssh"
    ssh_dir.mkdir(mode=0o700)
    path = ssh_dir / "ssh-device-query.sock"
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


@pytest.mark.skipif(sys.platform != "linux", reason="requires systemd socket activation")
def test_systemd_activates_service_on_first_query(tmp_path_factory: pytest.TempPathFactory) -> None:
    path = tmp_path_factory.mktemp("activation") / "sock"
    service = shutil.which("ssh-device-service")
    assert service is not None
    with subprocess.Popen(["systemd-socket-activate", "-l", str(path), service]) as unit:
        try:
            deadline = time.monotonic() + 5
            while not path.exists():
                assert unit.poll() is None
                assert time.monotonic() < deadline
                time.sleep(0.01)

            client = SocketDiscovery(path, lambda: pytest.fail("service was unreachable"))
            try:
                expected = YubikeyDiscovery().devices()
            except OSError:
                with pytest.raises(OSError):
                    client.devices()
            else:
                assert set(client.devices()) == set(expected)
        finally:
            unit.terminate()
