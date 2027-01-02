from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from mcp import Client
from workstation_mcp import Generation, server
from workstation_mcp.commands import LocalRunner
from workstation_mcp.files import LocalFiles
from workstation_mcp.jobs import Pueue


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[Client]:
    queue = Pueue(tmp_path / "pueue.yml", tmp_path)
    app = server(Generation(tmp_path / "context.json"), LocalRunner(), LocalFiles(), queue)
    async with Client(app, mode="legacy") as session:
        yield session
