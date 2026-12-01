import argparse
import contextlib
import os
import re
import socket
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import msgspec

from . import DEFAULT_IDENTITIES, Device, Discovery, device_path, read_identities


def socket_path() -> Path:
    return Path.home() / ".ssh" / "ssh-device-query.sock"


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

            client.sendall(b"devices\n")
            with client.makefile("rb") as stream:
                reply = stream.read()
        if reply.startswith(b"-"):
            raise OSError(msgspec.json.decode(reply[1:], type=str))
        if not reply.startswith(b"+") or not reply.endswith(b"\n"):
            raise ValueError("Invalid discovery reply")
        return msgspec.json.decode(reply[1:], type=list[Device])


def query(request: bytes, discovery: Discovery, manifest: Path) -> bytes:
    if request == b"devices\n":
        return msgspec.json.encode(discovery.devices())

    match = re.fullmatch(rb"(pin-first|device) (SHA256:[A-Za-z0-9+/]{43})\n", request)
    if match is None:
        raise ValueError("Invalid device query")
    path = device_path(
        read_identities(manifest),
        match[2].decode("ascii"),
        discovery,
        pin_first=match[1] == b"pin-first",
    )
    return path.encode()


def serve_request(
    listener: socket.socket, discovery: Discovery, manifest: Path = DEFAULT_IDENTITIES
) -> None:
    client, _ = listener.accept()
    with client:
        client.settimeout(5)
        try:
            with client.makefile("rb") as stream:
                request = stream.readline(80)
            reply = b"+" + query(request, discovery, manifest)
        except Exception as error:  # noqa: BLE001 -- USB backends have distinct error types.
            reply = b"-" + msgspec.json.encode(str(error))
        with contextlib.suppress(OSError):
            client.sendall(reply + b"\n")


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


def activation_listener() -> socket.socket:
    if sys.platform == "darwin":
        return launchd_listener()

    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise ValueError("Expected one listening socket from systemd")
    # systemd passes its listening descriptors consecutively, starting at 3.
    return socket.socket(fileno=3)


def main(argv: Sequence[str] | None = None) -> None:
    from . import hardware

    parser = argparse.ArgumentParser(description="Serve current SSH YubiKey device mappings")
    parser.add_argument("--socket", type=Path, help="Listen directly on this socket")
    args = parser.parse_args(argv)
    listener = standalone_listener(args.socket) if args.socket else activation_listener()
    with listener as server, contextlib.suppress(KeyboardInterrupt):
        while True:
            serve_request(server, hardware)
