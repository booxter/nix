from __future__ import annotations

import shutil
import sqlite3
import tarfile
import tempfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class BackupResult:
    archive: Path
    removed: tuple[Path, ...]


def copy_state(data_dir: Path, destination: Path) -> None:
    database_dir = (data_dir / "db").resolve()

    def ignore_database_files(directory: str, names: list[str]) -> set[str]:
        if Path(directory).resolve() != database_dir:
            return set()
        return {
            name
            for name in names
            if name
            in {
                "watchstate_v02.db",
                "watchstate_v02.db-shm",
                "watchstate_v02.db-wal",
            }
        }

    shutil.copytree(
        data_dir,
        destination,
        symlinks=True,
        copy_function=shutil.copy2,
        ignore=ignore_database_files,
    )


def snapshot_database(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (
        closing(sqlite3.connect(source)) as source_database,
        closing(sqlite3.connect(destination)) as destination_database,
    ):
        source_database.backup(destination_database)


def archive_state(state_dir: Path, destination: Path, data_dir: Path) -> None:
    # The privileged staging copy is owned by root. Restore files as the service
    # account so both WatchState and Redis can open their private directories.
    owner = data_dir.stat()

    def service_owner(entry: tarfile.TarInfo) -> tarfile.TarInfo:
        return entry.replace(uid=owner.st_uid, gid=owner.st_gid, uname="", gname="", deep=False)

    with tarfile.open(destination, "w:gz") as archive:
        archive.add(state_dir, arcname="state", filter=service_owner)


def prune_archives(staging_dir: Path, keep: int) -> tuple[Path, ...]:
    if keep < 0:
        raise ValueError("WatchState backup retention cannot be negative")
    archives = sorted(
        staging_dir.glob("watchstate-backup-*.tar.gz"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
        reverse=True,
    )
    removed = tuple(archives[keep:])
    for path in removed:
        path.unlink()
    return removed


def create_backup(
    *,
    data_dir: Path,
    staging_dir: Path,
    keep: int,
    now: Callable[[], datetime],
) -> BackupResult:
    timestamp = now().astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive_name = f"watchstate-backup-{timestamp}.tar.gz"
    with tempfile.TemporaryDirectory(prefix=".watchstate-backup.", dir=staging_dir) as work:
        work_dir = Path(work)
        state_dir = work_dir / "state"
        copy_state(data_dir, state_dir)
        snapshot_database(
            data_dir / "db/watchstate_v02.db",
            state_dir / "db/watchstate_v02.db",
        )
        temporary_archive = work_dir / archive_name
        archive_state(state_dir, temporary_archive, data_dir)
        destination = staging_dir / archive_name
        shutil.copyfile(temporary_archive, destination)
        destination.chmod(0o640)
    return BackupResult(
        archive=destination,
        removed=prune_archives(staging_dir, keep),
    )
