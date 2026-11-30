import argparse
import os
import pathlib
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, TypeAdapter


@dataclass(frozen=True)
class PublicKey:
    algorithm: str
    material: str

    @classmethod
    def parse(cls, text: str) -> "PublicKey":
        fields = text.split()
        if len(fields) < 2 or len(text.strip().splitlines()) != 1:
            raise ValueError("Expected one SSH public key")
        # Comments identify people or devices but are not part of the key.
        return cls(fields[0], fields[1])

    def git_value(self) -> str:
        return f"key::{self.algorithm} {self.material}"


class Commands(Protocol):
    def output(self, arguments: Sequence[str], *, socket: str | None = None) -> str: ...


class SystemCommands:
    def output(self, arguments: Sequence[str], *, socket: str | None = None) -> str:
        environment = (os.environ | {"SSH_AUTH_SOCK": socket}) if socket else None
        return subprocess.run(
            arguments, check=True, text=True, stdout=subprocess.PIPE, env=environment
        ).stdout


def select_key(
    approved: set[PublicKey],
    commands: Commands,
    local_command: str | None,
    forwarded: bool,
) -> PublicKey:
    selected = None
    # Forwarded sessions must never load the destination machine's identities.
    if local_command is not None and not forwarded:
        selected = PublicKey.parse(commands.output([local_command]))

    for line in commands.output(["ssh-add", "-L"]).splitlines():
        key = PublicKey.parse(line)
        if key in approved and (selected is None or key == selected):
            return key

    raise ValueError("No approved hardware signing key is available in the SSH agent.")


class Yubikey(BaseModel):
    kind: Literal["yubikey"]
    public_key: pathlib.Path
    handle: str
    serial: str

    def available_key(self, commands: Commands) -> PublicKey | None:
        try:
            commands.output(["ssh-device", "present", self.serial])
        except subprocess.CalledProcessError as error:
            if error.returncode == 3:
                return None
            raise

        expected = PublicKey.parse(self.public_key.read_text())
        loaded = PublicKey.parse(commands.output(["ssh-device", "load", self.handle]))
        if loaded != expected:
            raise ValueError(f"{self.handle} does not match the configured signing key")
        return expected


class Secretive(BaseModel):
    kind: Literal["secretive"]
    public_key: pathlib.Path
    socket: str

    def available_key(self, commands: Commands) -> PublicKey | None:
        try:
            keys = commands.output(["ssh-add", "-L"], socket=self.socket)
        except subprocess.CalledProcessError as error:
            # ssh-add returns 1 for an empty agent and 2 for a connection error.
            if (
                error.returncode == 1 and error.stdout.strip() == "The agent has no identities."
            ) or (error.returncode == 2 and not pathlib.Path(self.socket).exists()):
                return None
            raise
        expected = PublicKey.parse(self.public_key.read_text())
        return (
            expected
            if any(PublicKey.parse(line) == expected for line in keys.splitlines())
            else None
        )


type Signer = Yubikey | Secretive


def preferred_key(signers: Sequence[Signer], commands: Commands) -> PublicKey:
    for signer in signers:
        key = signer.available_key(commands)
        if key is not None:
            return key
    raise ValueError("No configured Git signing credential is available.")


def agent_for_signature(
    arguments: Sequence[str], signers: Sequence[Signer], forwarded: bool
) -> str | None:
    # Git passes the selected literal public key to ssh-keygen in a temporary
    # file. Route that exact request even if the keyboard has since disconnected.
    if forwarded or list(arguments[:2]) != ["-Y", "sign"] or "-U" not in arguments:
        return None

    key_file = pathlib.Path(arguments[arguments.index("-f") + 1])
    selected = PublicKey.parse(key_file.read_text())
    for signer in signers:
        if isinstance(signer, Secretive) and selected == PublicKey.parse(
            signer.public_key.read_text()
        ):
            return signer.socket
    return None


def run(argv: Sequence[str], commands: Commands, *, forwarded: bool) -> int:
    parser = argparse.ArgumentParser(description="Choose an approved Git SSH signing key")
    parser.add_argument("--approved-keys", required=True, type=pathlib.Path)
    parser.add_argument("--local-identity-command")
    parser.add_argument("--local-signers", type=pathlib.Path)
    parser.add_argument("--ssh-keygen", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    try:
        signers = (
            TypeAdapter(list[Signer]).validate_json(args.local_signers.read_bytes())
            if args.local_signers and not forwarded
            else []
        )
        if args.ssh_keygen is not None:
            environment = os.environ.copy()
            socket = agent_for_signature(args.ssh_keygen, signers, forwarded)
            if socket is not None:
                environment["SSH_AUTH_SOCK"] = socket
            os.execvpe("ssh-keygen", ["ssh-keygen", *args.ssh_keygen], environment)

        if signers:
            key = preferred_key(signers, commands)
        else:
            approved = {
                PublicKey.parse(line)
                for line in args.approved_keys.read_text().splitlines()
                if line.strip()
            }
            key = select_key(approved, commands, args.local_identity_command, forwarded)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"git-hardware-signing-key: {error}", file=sys.stderr)
        return 1

    print(key.git_value())
    return 0


def main() -> int:
    return run(sys.argv[1:], SystemCommands(), forwarded=bool(os.environ.get("SSH_CONNECTION")))
