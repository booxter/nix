import os
import signal
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import DEVNULL
from typing import Protocol

import anyio
from anyio.abc import ByteReceiveStream
from pydantic import BaseModel
from zoltar_mcp import ToolError

STREAM_LIMIT = 64 * 1024


class CommandResult(BaseModel):
    exit_code: int
    timed_out: bool
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool


class Runner(Protocol):
    async def run(self, argv: list[str], cwd: Path, timeout_seconds: int) -> CommandResult: ...


@dataclass
class CapturedStream:
    data: bytearray = field(default_factory=bytearray)
    truncated: bool = False

    async def drain(self, stream: ByteReceiveStream) -> None:
        # Keep draining after the limit so a full pipe cannot block the child.
        async for chunk in stream:
            remaining = STREAM_LIMIT - len(self.data)
            self.data.extend(chunk[:remaining])
            if len(chunk) > remaining:
                self.truncated = True


def require_directory(directory: Path) -> None:
    if not directory.is_absolute() or not directory.is_dir():
        raise ToolError("invalid_cwd", "Expected an existing absolute directory")


def validate_command(argv: list[str]) -> None:
    if not argv or not argv[0] or any("\0" in arg for arg in argv):
        raise ToolError("invalid_command", "Expected an executable and valid arguments")


def command_environment() -> dict[str, str]:
    allowed = ("HOME", "USER", "LOGNAME", "LANG", "PATH", "TMPDIR", "NIX_PATH", "SSL_CERT_FILE")
    return {key: os.environ[key] for key in allowed if key in os.environ}


class LocalRunner:
    async def run(self, argv: list[str], cwd: Path, timeout_seconds: int) -> CommandResult:
        validate_command(argv)
        await anyio.to_thread.run_sync(require_directory, cwd)
        stdout = CapturedStream()
        stderr = CapturedStream()
        process = await anyio.open_process(
            argv, cwd=cwd, env=command_environment(), stdin=DEVNULL, start_new_session=True
        )
        try:
            assert process.stdout is not None and process.stderr is not None
            with anyio.move_on_after(timeout_seconds) as deadline:
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(stdout.drain, process.stdout)
                    tasks.start_soon(stderr.drain, process.stderr)
                    await process.wait()
        finally:
            # Also stop descendants on request cancellation or a parent exiting early.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            with anyio.CancelScope(shield=True):
                await process.aclose()

        assert process.returncode is not None
        return CommandResult(
            exit_code=process.returncode,
            timed_out=deadline.cancel_called,
            stdout=stdout.data.decode(errors="replace"),
            stderr=stderr.data.decode(errors="replace"),
            stdout_truncated=stdout.truncated,
            stderr_truncated=stderr.truncated,
        )
