import codecs
import fcntl
import hashlib
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

import pygit2
from atomic_file_writes import atomic_path
from pydantic import BaseModel
from pygit2.enums import DeltaStatus

PAGE_SIZE = 64 * 1024
MAX_SIZE = 8 * 1024 * 1024


class FileError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Revision(BaseModel):
    revision: str


class Page(Revision):
    text: str
    next_offset: int
    eof: bool


class Files(Protocol):
    def read(self, path: Path, offset: int, limit: int) -> Page: ...
    def write(self, path: Path, text: str, revision: str | None) -> Revision: ...
    def patch(self, cwd: Path, patch: str) -> Revision: ...


def validate(data: bytes) -> None:
    if len(data) > MAX_SIZE:
        raise FileError("too_large", "Text files and patches are limited to 8 MiB")
    if b"\0" in data:
        raise FileError("binary", "Expected UTF-8 text without NUL bytes")
    try:
        data.decode()
    except UnicodeDecodeError as error:
        raise FileError("binary", "Expected UTF-8 text") from error


def snapshot(path: Path) -> bytes:
    # A FIFO must not block a worker while we check the open descriptor.
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FileError("invalid_path", "Expected a regular file")
        data = stream.read(MAX_SIZE + 1)
    validate(data)
    return data


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalFiles:
    def read(self, path: Path, offset: int, limit: int) -> Page:
        data = snapshot(path)
        if not 0 <= offset <= len(data) or not 1 <= limit <= PAGE_SIZE:
            raise FileError("invalid_range", "Check byte offset and page size (1 to 65536)")

        # Keep an incomplete trailing character for the next page.
        decoder = codecs.getincrementaldecoder("utf-8")()
        try:
            text = decoder.decode(data[offset : offset + limit])
        except UnicodeDecodeError as error:
            raise FileError("invalid_range", "Offset splits a character") from error
        if not text and offset < len(data):
            raise FileError("invalid_range", "Page too small for the next character")
        end = offset + len(text.encode())
        return Page(text=text, revision=digest(data), next_offset=end, eof=end == len(data))

    def write(self, path: Path, text: str, revision: str | None) -> Revision:
        data = text.encode()
        validate(data)
        if not path.parent.is_dir():
            raise FileError("not_found", "Parent directory does not exist")
        if revision is None:
            with atomic_path(path, create_only=True) as temporary:
                temporary.write_bytes(data)
        else:
            self._replace(path, data, revision)
        return Revision(revision=digest(data))

    def _replace(self, path: Path, data: bytes, revision: str) -> None:
        # Lock the directory because atomic replacement changes the file inode.
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise FileError("invalid_path", "Cannot replace a symbolic link")
            if not stat.S_ISREG(mode):
                raise FileError("invalid_path", "Expected a regular file")
            if not os.access(path, os.W_OK):
                raise PermissionError
            with atomic_path(path) as temporary:
                temporary.write_bytes(data)
                if digest(snapshot(path)) != revision:
                    raise FileError("stale", "File changed since it was read")
        finally:
            os.close(directory)

    def patch(self, cwd: Path, patch: str) -> Revision:
        validate(patch.encode())
        try:
            diff = pygit2.Diff.parse_diff(patch)
        except (ValueError, pygit2.GitError) as error:
            raise FileError("invalid_patch", "Expected a Git unified diff") from error
        relative = patch_target(diff)
        path = cwd / relative
        original = snapshot(path)

        # Let libgit2 check every hunk on a private copy. The real checkout
        # and index stay untouched until the revision-checked replacement.
        with TemporaryDirectory() as directory:
            repo = pygit2.init_repository(directory)
            copy = Path(directory) / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(original)
            try:
                repo.apply(diff)
            except pygit2.GitError as error:
                raise FileError("stale", "Patch does not apply to current text") from error
            updated = snapshot(copy)
        return self.write(path, updated.decode(), digest(original))


def patch_target(diff: pygit2.Diff) -> Path:
    patch = diff[0] if len(diff) == 1 else None
    if patch is None or not patch.hunks:
        raise FileError("invalid_patch", "Expected one text file with changes")
    delta = patch.delta
    path = Path(delta.new_file.path)
    if (
        delta.status != DeltaStatus.MODIFIED
        or delta.old_file.path != delta.new_file.path
        or delta.old_file.mode != delta.new_file.mode
        or path.is_absolute()
        or ".." in path.parts
        or any(part.casefold() == ".git" for part in path.parts)
    ):
        raise FileError("invalid_patch", "Only in-place text edits are supported")
    return path
