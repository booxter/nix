import json
from pathlib import Path

import anyio
import pytest
from mcp import Client

pytestmark = pytest.mark.anyio


async def test_discovery_and_generation_switch(tmp_path: Path, client: Client) -> None:
    path = anyio.Path(tmp_path, "context.json")
    names = [tool.name for tool in (await client.list_tools()).tools]
    assert set(names) == {
        "context",
        "exec",
        "read_file",
        "write_file",
        "apply_patch",
        "submit",
        "jobs",
        "output",
        "cancel",
    }
    for revision in ("first", "second"):
        config = {
            "source": "/home/agent/src",
            "scratch": "/home/agent/tmp",
            "revision": revision,
            "instructions": f"Guidance for {revision}",
        }
        await path.write_text(json.dumps({**config, "private": "omit"}))
        result = await client.call_tool("context")
        assert not result.is_error
        assert result.structured_content == {**config, "tools": names}
        assert "omit" not in str(result.content)


async def test_context_failures(tmp_path: Path, client: Client) -> None:
    path = anyio.Path(tmp_path, "context.json")
    for data, code in [
        (None, "unavailable"),
        (b"private", "invalid_context"),
        (b" " * 65537, "too_large"),
    ]:
        if data is not None:
            await path.write_bytes(data)
        result = await client.call_tool("context")
        assert result.is_error
        assert result.structured_content["code"] == code
        assert "private" not in str(result)
