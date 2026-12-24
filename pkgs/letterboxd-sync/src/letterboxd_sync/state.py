import hashlib
import sqlite3
import time
from collections.abc import Callable, Iterable, Sequence
from http.cookiejar import MozillaCookieJar
from pathlib import Path

from atomic_file_writes import atomic_path, write_text_atomic

UNMATCHED_RETRY_SECONDS = 7 * 24 * 60 * 60


class State:
    def __init__(
        self, directory: Path, account: str, *, clock: Callable[[], float] = time.time
    ) -> None:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.clock = clock
        # Keep account names out of filenames and operational output.
        self.scope = hashlib.sha256(account.casefold().encode()).hexdigest()
        self.database = sqlite3.connect(directory / "state.sqlite")
        self.database.execute(
            "CREATE TABLE IF NOT EXISTS imported "
            "(account TEXT, imdb TEXT, PRIMARY KEY (account, imdb))"
        )
        self.database.execute(
            "CREATE TABLE IF NOT EXISTS unmatched "
            "(account TEXT, imdb TEXT, retry_after REAL NOT NULL, PRIMARY KEY (account, imdb))"
        )

    def pending(self, movies: Iterable[str]) -> tuple[str, ...]:
        excluded = {
            row[0]
            for row in self.database.execute(
                "SELECT imdb FROM imported WHERE account = ? "
                "UNION ALL SELECT imdb FROM unmatched WHERE account = ? AND retry_after > ?",
                (self.scope, self.scope, self.clock()),
            )
        }
        return tuple(sorted(set(movies) - excluded))

    def record(self, movies: Sequence[str], unmatched: Iterable[str]) -> None:
        imported = [(self.scope, movie) for movie in movies]
        retry_after = self.clock() + UNMATCHED_RETRY_SECONDS
        with self.database:
            self.database.executemany("INSERT OR IGNORE INTO imported VALUES (?, ?)", imported)
            self.database.executemany(
                "DELETE FROM unmatched WHERE account = ? AND imdb = ?", imported
            )
            self.database.executemany(
                "INSERT OR REPLACE INTO unmatched VALUES (?, ?, ?)",
                ((self.scope, movie, retry_after) for movie in unmatched),
            )

    def close(self) -> None:
        self.database.close()


class Cookies:
    def __init__(self, seed: Path, directory: Path) -> None:
        self.path = directory / "cookies.txt"
        self.fingerprint_path = directory / "cookie-seed.sha256"
        self.fingerprint = hashlib.sha256(seed.read_bytes()).hexdigest()
        previous = self.fingerprint_path.read_text() if self.fingerprint_path.exists() else None
        self.jar = MozillaCookieJar()
        source = self.path if previous == self.fingerprint and self.path.exists() else seed
        self.jar.load(str(source), ignore_discard=True)

    def save(self) -> None:
        with atomic_path(self.path, mode=0o600) as temporary:
            self.jar.save(str(temporary), ignore_discard=True)
        write_text_atomic(self.fingerprint_path, self.fingerprint, mode=0o600)
