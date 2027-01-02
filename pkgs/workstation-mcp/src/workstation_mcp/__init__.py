from pathlib import Path
from typing import Protocol

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError
from workstation_mcp.commands import LocalRunner, Runner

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


def server(source: ContextSource, runner: Runner) -> MCPServer:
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
        if not directory.is_absolute() or not await anyio.Path(directory).is_dir():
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

    return app


def main() -> None:
    server(Generation(Path("/etc/workstation-mcp/context.json")), LocalRunner()).run()
