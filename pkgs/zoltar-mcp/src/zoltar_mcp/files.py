import codecs
import errno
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
from zoltar_mcp import ToolError

PAGE_SIZE = 64 * 1024
MAX_SIZE = 8 * 1024 * 1024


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
        raise ToolError("too_large", "Text files and patches are limited to 8 MiB")
    if b"\0" in data:
        raise ToolError("binary", "Expected UTF-8 text without NUL bytes")
    try:
        data.decode()
    except UnicodeDecodeError as error:
        raise ToolError("binary", "Expected UTF-8 text") from error


def read_regular(path: Path, size: int, *, offset: int = 0, follow_links: bool = False) -> bytes:
    # A FIFO must not block a worker while we check the open descriptor.
    flags = os.O_RDONLY | os.O_NONBLOCK
    if not follow_links:
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ToolError("invalid_path", "Unexpected symbolic link") from error
        raise
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("invalid_path", "Expected a regular file")
        if offset:
            if offset > info.st_size:
                raise ToolError("invalid_range", "Offset exceeds file size")
            stream.seek(offset)
        return stream.read(size)


def snapshot(path: Path) -> bytes:
    data = read_regular(path, MAX_SIZE + 1, follow_links=True)
    validate(data)
    return data


def decode_page(data: bytes, limit: int, *, eof: bool, errors: str = "strict") -> tuple[str, int]:
    # Keep incomplete UTF-8 for the next page. Replacement characters in logs
    # can encode to a different number of bytes than the original input.
    decoder = codecs.getincrementaldecoder("utf-8")(errors=errors)
    page = data[:limit]
    try:
        text = decoder.decode(page, final=eof)
    except UnicodeDecodeError as error:
        raise ToolError("invalid_range", "Offset splits a character") from error
    consumed = len(page) - len(decoder.getstate()[0])
    if not consumed and len(data) > limit:
        raise ToolError("invalid_range", "Page too small for the next character")
    return text, consumed


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalFiles:
    def read(self, path: Path, offset: int, limit: int) -> Page:
        data = snapshot(path)
        if not 0 <= offset <= len(data) or not 1 <= limit <= PAGE_SIZE:
            raise ToolError("invalid_range", "Check byte offset and page size (1 to 65536)")

        eof = offset + limit >= len(data)
        text, consumed = decode_page(data[offset : offset + limit + 1], limit, eof=eof)
        return Page(text=text, revision=digest(data), next_offset=offset + consumed, eof=eof)

    def write(self, path: Path, text: str, revision: str | None) -> Revision:
        data = text.encode()
        validate(data)
        if not path.parent.is_dir():
            raise ToolError("not_found", "Parent directory does not exist")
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
                raise ToolError("invalid_path", "Cannot replace a symbolic link")
            if not stat.S_ISREG(mode):
                raise ToolError("invalid_path", "Expected a regular file")
            if not os.access(path, os.W_OK):
                raise PermissionError
            with atomic_path(path) as temporary:
                temporary.write_bytes(data)
                if digest(read_regular(path, MAX_SIZE + 1)) != revision:
                    raise ToolError("stale", "File changed since it was read")
        finally:
            os.close(directory)

    def patch(self, cwd: Path, patch: str) -> Revision:
        validate(patch.encode())
        try:
            diff = pygit2.Diff.parse_diff(patch)
        except (ValueError, pygit2.GitError) as error:
            raise ToolError("invalid_patch", "Expected a Git unified diff") from error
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
                raise ToolError("stale", "Patch does not apply to current text") from error
            updated = snapshot(copy)
        self._replace(path, updated, digest(original))
        return Revision(revision=digest(updated))


def patch_target(diff: pygit2.Diff) -> Path:
    patch = diff[0] if len(diff) == 1 else None
    if patch is None or not patch.hunks:
        raise ToolError("invalid_patch", "Expected one text file with changes")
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
        raise ToolError("invalid_patch", "Only in-place text edits are supported")
    return path
