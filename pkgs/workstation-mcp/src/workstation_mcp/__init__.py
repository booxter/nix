import argparse
from collections.abc import Callable
from pathlib import Path
from subprocess import SubprocessError
from typing import Protocol
from uuid import UUID

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError
from workstation_mcp.commands import LocalRunner, Runner
from workstation_mcp.files import PAGE_SIZE, FileError, Files, LocalFiles
from workstation_mcp.jobs import JobError, Pueue, Queue

MAX_CONTEXT = 64 * 1024


class Workspace(BaseModel):
    revision: str
    instructions: str
    source: str
    scratch: str


class Context(Workspace):
    tools: list[str]


class ContextSource(Protocol):
    def read(self) -> bytes: ...


class Generation:
    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> bytes:
        # Reopen after every generation switch, even for existing sessions.
        with self.path.open("rb") as stream:
            return stream.read(MAX_CONTEXT + 1)


def failure(code: str, message: str) -> CallToolResult:
    return CallToolResult(
        is_error=True,
        content=[TextContent(text=message)],
        structured_content={"code": code, "message": message},
    )


def success(result: BaseModel) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(text=result.model_dump_json())],
        structured_content=result.model_dump(mode="json"),
    )


async def valid_directory(directory: Path) -> bool:
    return directory.is_absolute() and await anyio.Path(directory).is_dir()


async def file_operation(cwd: str, operation: Callable[[Path], BaseModel]) -> CallToolResult:
    directory = Path(cwd)
    if not await valid_directory(directory):
        return failure("invalid_cwd", "Expected an existing absolute directory")
    try:
        return success(await anyio.to_thread.run_sync(operation, directory))
    except FileError as error:
        return failure(error.code, str(error))
    except FileExistsError:
        return failure("stale", "File already exists")
    except FileNotFoundError:
        return failure("not_found", "Path does not exist")
    except PermissionError:
        return failure("permission_denied", "Access denied")
    except (ValueError, IsADirectoryError, NotADirectoryError):
        return failure("invalid_path", "Expected a valid file path")
    except OSError:
        return failure("io_error", "File operation failed")


async def queue_operation(queue: Queue, operation: Callable[[], BaseModel]) -> CallToolResult:
    def run() -> BaseModel:
        with queue.locked():
            return operation()

    try:
        return success(await anyio.to_thread.run_sync(run))
    except JobError as error:
        return failure(error.code, str(error))
    except (OSError, SubprocessError, ValueError):
        return failure(
            "queue_unavailable", "Cannot confirm queue state. Reuse the same request ID."
        )


def valid_command(argv: list[str]) -> bool:
    return bool(argv and argv[0]) and not any("\0" in arg for arg in argv)


def server(source: ContextSource, runner: Runner, files: Files, queue: Queue) -> MCPServer:
    app = MCPServer("workstation")

    @app.tool()
    async def context() -> CallToolResult:
        """Get engineering instructions, workspace paths, revision and available tools."""
        try:
            data = source.read()
        except OSError:
            return failure("unavailable", "Cannot read workstation configuration")

        if len(data) > MAX_CONTEXT:
            return failure("too_large", "Workstation configuration exceeds 64 KiB")
        try:
            workspace = Workspace.model_validate_json(data)
        except ValidationError:
            return failure("invalid_context", "Invalid workstation configuration")

        result = Context(
            **workspace.model_dump(), tools=[tool.name for tool in await app.list_tools()]
        )
        return success(result)

    @app.tool(name="exec")
    async def execute(argv: list[str], cwd: str, timeout_seconds: int = 30) -> CallToolResult:
        """Run argv in an absolute directory for up to ten minutes. Never retry automatically."""
        directory = Path(cwd)
        if not await valid_directory(directory):
            return failure("invalid_cwd", "Expected an existing absolute directory")
        if not valid_command(argv):
            return failure("invalid_command", "Expected an executable and valid arguments")
        if not 1 <= timeout_seconds <= 600:
            return failure("invalid_timeout", "Timeout must be between 1 and 600 seconds")

        try:
            return success(await runner.run(argv, directory, timeout_seconds))
        except FileNotFoundError:
            return failure("not_found", "Executable or interpreter not found")
        except PermissionError:
            return failure("permission_denied", "Cannot execute command")
        except OSError:
            return failure("execution_failed", "Cannot start command")

    register_jobs(app, queue)
    register_files(app, files)
    return app


def register_jobs(app: MCPServer, queue: Queue) -> None:
    @app.tool()
    async def submit(argv: list[str], cwd: str, request_id: UUID) -> CallToolResult:
        """Queue argv. Supply a fresh UUID per job and reuse it if a response is lost."""
        directory = Path(cwd)
        if not await valid_directory(directory):
            return failure("invalid_cwd", "Expected an existing absolute directory")
        if not valid_command(argv):
            return failure("invalid_command", "Expected an executable and valid arguments")
        return await queue_operation(queue, lambda: queue.submit(argv, directory, request_id))

    @app.tool()
    async def jobs(cursor: UUID | None = None, limit: int = 25) -> CallToolResult:
        """List retained jobs with their working directories, states and exit codes."""
        return await queue_operation(queue, lambda: queue.jobs(cursor, limit))

    @app.tool()
    async def output(id: UUID, offset: int = 0, limit: int = PAGE_SIZE) -> CallToolResult:
        """Read a bounded page of combined job output by byte offset."""
        return await queue_operation(queue, lambda: queue.output(id, offset, limit))

    @app.tool()
    async def cancel(id: UUID) -> CallToolResult:
        """Request cancellation and return the latest job state."""
        return await queue_operation(queue, lambda: queue.cancel(id))


def register_files(app: MCPServer, files: Files) -> None:
    @app.tool()
    async def read_file(
        path: str, cwd: str, offset: int = 0, limit: int = PAGE_SIZE
    ) -> CallToolResult:
        """Read a page of UTF-8 text starting at a byte offset and return the file revision."""
        return await file_operation(cwd, lambda root: files.read(root / path, offset, limit))

    @app.tool()
    async def write_file(path: str, cwd: str, text: str, revision: str | None) -> CallToolResult:
        """Replace UTF-8 text at the given revision. Pass null only to create a new file."""
        return await file_operation(cwd, lambda root: files.write(root / path, text, revision))

    @app.tool()
    async def apply_patch(cwd: str, patch: str) -> CallToolResult:
        """Apply a Git unified diff to one existing text file relative to cwd."""
        return await file_operation(cwd, lambda root: files.patch(root, patch))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http-port", type=int, help="Serve MCP on IPv4 loopback")
    args = parser.parse_args()
    source = Generation(Path("/etc/workstation-mcp/context.json"))
    queue = Pueue(Path("/etc/workstation-pueue.yml"), Path("/var/lib/workstation-jobs"))
    app = server(source, LocalRunner(), LocalFiles(), queue)
    if args.http_port is None:
        app.run()
    else:
        app.run(
            transport="streamable-http",
            host="127.0.0.1",
            port=args.http_port,
            stateless_http=True,
            json_response=True,
        )
