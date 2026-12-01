import argparse
import contextlib
import os
import socket
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import msgspec

from . import Device


def socket_path() -> Path:
    return Path.home() / ".ssh" / "ssh-device.sock"


@dataclass
class SocketDiscovery:
    path: Path
    fallback: Callable[[], Sequence[Device]]

    def devices(self) -> Sequence[Device]:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            try:
                # The service can influence which device receives a PIN.
                # Only trust a socket in the user's own protected directory.
                directory = self.path.parent.stat()
                if directory.st_uid != os.getuid() or directory.st_mode & 0o022:
                    raise PermissionError(
                        f"Insecure discovery socket directory: {self.path.parent}"
                    )
                client.connect(str(self.path))
            except (FileNotFoundError, ConnectionRefusedError):
                return self.fallback()

            with client.makefile("rb") as stream:
                reply = msgspec.json.decode(stream.read(), type=list[Device] | str)
        if isinstance(reply, str):
            raise OSError(reply)
        return reply


def serve_request(listener: socket.socket, discover: Callable[[], Sequence[Device]]) -> None:
    client, _ = listener.accept()
    with client:
        # Connecting is the entire request. No agent socket, PIN or key handle
        # crosses this boundary, and each reply describes a fresh USB scan.
        try:
            reply = msgspec.json.encode(discover())
        except Exception as error:  # noqa: BLE001 -- USB backends have distinct error types.
            reply = msgspec.json.encode(str(error))
        client.settimeout(5)
        with contextlib.suppress(OSError):
            client.sendall(reply)


def launchd_listener() -> socket.socket:
    import ctypes

    libc = ctypes.CDLL(None)
    descriptors = ctypes.POINTER(ctypes.c_int)()
    count = ctypes.c_size_t()
    error = libc.launch_activate_socket(
        b"discovery", ctypes.byref(descriptors), ctypes.byref(count)
    )
    if error:
        raise OSError(error, os.strerror(error))
    try:
        if count.value != 1:
            raise ValueError("Expected one launchd discovery socket")
        return socket.socket(fileno=descriptors[0])
    finally:
        libc.free(descriptors)


@contextlib.contextmanager
def standalone_listener(path: Path) -> Iterator[socket.socket]:
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        try:
            path.chmod(0o600)
            listener.listen()
            yield listener
        finally:
            path.unlink(missing_ok=True)


def main(argv: Sequence[str] | None = None) -> None:
    from .hardware import connected_devices

    parser = argparse.ArgumentParser(description="Serve current SSH YubiKey device mappings")
    parser.add_argument("--socket", type=Path, help="Listen directly instead of using launchd")
    args = parser.parse_args(argv)
    listener = standalone_listener(args.socket) if args.socket else launchd_listener()
    with listener as server, contextlib.suppress(KeyboardInterrupt):
        while True:
            serve_request(server, connected_devices)
