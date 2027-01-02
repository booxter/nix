import asyncio
import json
from pathlib import Path

from mcp import Client
from workstation_mcp import Generation, server
from workstation_mcp.commands import LocalRunner


def test_discovery_and_generation_switch(tmp_path: Path) -> None:
    path = tmp_path / "context.json"

    async def exercise() -> None:
        async with Client(server(Generation(path), LocalRunner()), mode="legacy") as client:
            names = [tool.name for tool in (await client.list_tools()).tools]
            assert set(names) == {"context", "exec"}
            for revision in ("first", "second"):
                config = {
                    "source": "/home/agent/src",
                    "scratch": "/home/agent/tmp",
                    "revision": revision,
                    "instructions": f"Guidance for {revision}",
                }
                path.write_text(json.dumps({**config, "private": "omit"}))
                result = await client.call_tool("context")
                assert not result.is_error
                assert result.structured_content == {**config, "tools": names}
                assert "omit" not in str(result.content)

    asyncio.run(exercise())


def test_context_failures(tmp_path: Path) -> None:
    path = tmp_path / "context.json"

    async def exercise() -> None:
        async with Client(server(Generation(path), LocalRunner()), mode="legacy") as client:
            for data, code in [
                (None, "unavailable"),
                (b"private", "invalid_context"),
                (b" " * 65537, "too_large"),
            ]:
                if data is not None:
                    path.write_bytes(data)
                result = await client.call_tool("context")
                assert result.is_error
                assert result.structured_content["code"] == code
                assert "private" not in str(result)

    asyncio.run(exercise())
