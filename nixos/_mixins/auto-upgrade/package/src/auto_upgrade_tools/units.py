"""Inspect queued and running work before switching or rebooting."""

import os
import pwd
from collections.abc import Iterable
from typing import Protocol, TextIO

from pystemd.systemd1 import Manager


class UnitSource(Protocol):
    def user_manager(self, account: str) -> str | None: ...
    def busy_units(self) -> Iterable[str]: ...


class Systemd:
    def user_manager(self, account: str) -> str | None:
        try:
            uid = pwd.getpwnam(account).pw_uid
        except KeyError:
            # A candidate's guard runs before activation creates new accounts.
            return None
        return f"user@{uid}.service"

    def busy_units(self) -> Iterable[str]:
        # ListUnits reports jobs and active states in one snapshot. A queued
        # oneshot can still be inactive while its prerequisites are starting.
        with Manager() as manager:
            for name, _, _, state, _, _, _, job, _, _ in manager.Manager.ListUnits():
                if job or state not in (b"inactive", b"failed"):
                    yield name.decode()


def check_units(source: UnitSource, units: list[str], users: list[str], stderr: TextIO) -> int:
    watched = set(units)
    for user in users:
        manager = source.user_manager(user)
        if manager is not None:
            watched.add(manager)

    busy = watched.intersection(source.busy_units())
    if not busy:
        return 0
    print(f"Waiting for {', '.join(sorted(busy))}", file=stderr)
    return os.EX_TEMPFAIL
