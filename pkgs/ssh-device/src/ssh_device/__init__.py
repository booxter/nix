import argparse
import base64
import hashlib
import os
import pathlib
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import msgspec

DEFAULT_IDENTITIES = pathlib.Path("/etc/ssh/ssh-device-identities.json")


@dataclass(frozen=True)
class Identity:
    serial: str
    public_key: str
    pin_first: bool = False

    @property
    def fingerprint(self) -> str:
        encoded = self.public_key.split()[1]
        digest = hashlib.sha256(base64.b64decode(encoded, validate=True)).digest()
        return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


@dataclass(frozen=True)
class Device:
    serial: str
    path: str


class Discovery(Protocol):
    def devices(self) -> Sequence[Device]: ...


class Agent(Protocol):
    def fingerprints(self) -> set[str]: ...

    def add(self, path: pathlib.Path) -> None: ...

    def remove(self, path: pathlib.Path) -> None: ...


@dataclass
class OpenSSHAgent:
    environment: Mapping[str, str] | None = None

    def fingerprints(self) -> set[str]:
        result = subprocess.run(
            ["ssh-add", "-L"], capture_output=True, text=True, env=self.environment, check=False
        )
        if result.returncode == 1:
            return set()
        result.check_returncode()
        return {
            Identity(serial="", public_key=line).fingerprint for line in result.stdout.splitlines()
        }

    def add(self, path: pathlib.Path) -> None:
        subprocess.run(["ssh-add", "-q", str(path)], check=True, env=self.environment)

    def remove(self, path: pathlib.Path) -> None:
        subprocess.run(
            ["ssh-add", "-q", "-d", str(path) + ".pub"], check=True, env=self.environment
        )


def libfido_path(path: str, platform: str) -> str:
    # python-fido2 and libfido2 use the same IOKit registry ID,
    # but nixpkgs builds libfido2 with HIDAPI, which prefixes it with DevSrvsID:.
    if platform == "darwin":
        return "DevSrvsID:" + path

    return path


class YubikeyDiscovery:
    def devices(self) -> Sequence[Device]:
        # Most clients use the service, and unknown keys need no scan at all.
        from . import hardware

        return hardware.devices()


def read_identities(path: pathlib.Path) -> list[Identity]:
    return msgspec.json.decode(path.read_bytes(), type=list[Identity])


def device_path(
    identities: Sequence[Identity],
    fingerprint: str,
    discovery: Discovery,
    *,
    pin_first: bool = False,
) -> str:
    candidates = (key for key in identities if not pin_first or key.pin_first)
    identity = next((key for key in candidates if key.fingerprint == fingerprint), None)
    if identity is None:
        # Unknown identities retain OpenSSH's normal discovery behavior.
        return ""

    matches = [device for device in discovery.devices() if device.serial == identity.serial]
    if len(matches) != 1:
        raise ValueError(f"Expected one connected YubiKey with serial {identity.serial}")

    return matches[0].path


def preferred_identity(
    identities: Sequence[Identity], serials: Sequence[str], discovery: Discovery
) -> Identity:
    present = {device.serial for device in discovery.devices()}
    for serial in serials:
        if serial in present:
            for identity in identities:
                if identity.serial == serial:
                    return identity

    raise ValueError("No preferred YubiKey is connected")


def load_identity(
    identities: Sequence[Identity],
    paths: Sequence[pathlib.Path],
    discovery: Discovery,
    agent: Agent,
) -> Identity:
    by_fingerprint = {key.fingerprint: key for key in identities}
    handles = []
    for path in paths:
        public_key = pathlib.Path(str(path) + ".pub").read_text()
        fingerprint = Identity(serial="", public_key=public_key).fingerprint
        if fingerprint not in by_fingerprint:
            raise ValueError(f"No YubiKey inventory entry for {path}")
        handles.append((path, by_fingerprint[fingerprint]))

    candidates = [key for _, key in handles]
    selected = preferred_identity(candidates, [key.serial for key in candidates], discovery)
    loaded = agent.fingerprints()
    selected_path = next(path for path, key in handles if key == selected)
    if selected.fingerprint not in loaded:
        agent.add(selected_path)

    # Remove only the other configured handles. Unrelated agent keys survive,
    # and an unavailable token cannot remain first for forwarded authentication.
    for path, key in handles:
        if key != selected and key.fingerprint in loaded:
            agent.remove(path)
    return selected


def run(argv: Sequence[str], discovery: Discovery, agent: Agent | None = None) -> int:
    parser = argparse.ArgumentParser(description="Select an SSH YubiKey without a touch")
    parser.add_argument(
        "--identities",
        type=pathlib.Path,
        default=DEFAULT_IDENTITIES,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    present = commands.add_parser("present", help="Exit 0 if connected, 3 if absent")
    present.add_argument("serial")
    device = commands.add_parser("device")
    device.add_argument("fingerprint")
    pin_first = commands.add_parser(
        "pin-first", help="Exit 0 for a connected PIN-first key, 3 for ordinary prompting"
    )
    pin_first.add_argument("fingerprint")
    preferred = commands.add_parser("preferred")
    preferred.add_argument("serials", nargs="+")
    load = commands.add_parser("load")
    load.add_argument("paths", nargs="+", type=pathlib.Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "present":
            return 0 if any(device.serial == args.serial for device in discovery.devices()) else 3

        identities = read_identities(args.identities)
        if args.command == "pin-first":
            return 0 if device_path(identities, args.fingerprint, discovery, pin_first=True) else 3
        if args.command == "device":
            path = device_path(identities, args.fingerprint, discovery)
            if path:
                print(path)
        elif args.command == "preferred":
            print(preferred_identity(identities, args.serials, discovery).public_key.strip())
        else:
            if os.environ.get("SSH_CONNECTION"):
                raise ValueError("Refusing to change a forwarded agent")
            selected = load_identity(identities, args.paths, discovery, agent or OpenSSHAgent())
            print(selected.public_key.strip())
    except (OSError, ValueError, msgspec.DecodeError, subprocess.CalledProcessError) as error:
        print(f"ssh-device: {error}", file=sys.stderr)
        return 1

    return 0


def main() -> int:
    if sys.platform == "darwin":
        from .service import SocketDiscovery, socket_path

        return run(sys.argv[1:], SocketDiscovery(socket_path(), YubikeyDiscovery().devices))
    return run(sys.argv[1:], YubikeyDiscovery())
