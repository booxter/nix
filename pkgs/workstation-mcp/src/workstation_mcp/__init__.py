from pathlib import Path
from typing import Protocol

from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError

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


def server(source: ContextSource) -> MCPServer:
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
        return CallToolResult(
            content=[TextContent(text=result.model_dump_json())],
            structured_content=result.model_dump(),
        )

    return app


def main() -> None:
    server(Generation(Path("/etc/workstation-mcp/context.json"))).run()
