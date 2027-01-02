from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError
from workstation_mcp.commands import LocalRunner, Runner
from workstation_mcp.files import PAGE_SIZE, FileError, Files, LocalFiles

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


def server(source: ContextSource, runner: Runner, files: Files) -> MCPServer:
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
        if not argv or not argv[0] or any("\0" in arg for arg in argv):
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

    return app


def main() -> None:
    source = Generation(Path("/etc/workstation-mcp/context.json"))
    server(source, LocalRunner(), LocalFiles()).run()
