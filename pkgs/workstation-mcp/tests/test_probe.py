import json
from pathlib import Path

import anyio
import pytest
from mcp import Client
from workstation_mcp import Generation, server
from workstation_mcp.commands import LocalRunner
from workstation_mcp.files import LocalFiles
from workstation_mcp.jobs import Pueue
from workstation_mcp.probe import probe


@pytest.mark.anyio
async def test_probe_without_daemon(tmp_path: Path) -> None:
    context = tmp_path / "context.json"
    context.write_text(
        json.dumps(
            {
                "scratch": str(tmp_path),
                "source": str(tmp_path),
                "revision": "test",
                "instructions": "private-canary",
            }
        )
    )
    queue = Pueue(tmp_path / "pueue.yml", tmp_path)
    app = server(Generation(context), LocalRunner(), LocalFiles(), queue)
    metrics = (await probe(Client(app, mode="legacy"), tmp_path, False)).decode()
    for component in ("initialize", "discovery", "context", "exec", "workspace"):
        assert f'workstation_probe_success{{check="{component}"}} 1' in metrics
    assert 'workstation_probe_success{check="queue"} 0' in metrics
    assert 'workstation_probe_success{check="tunnel"} 0' in metrics
    assert "workstation_probe_duration_seconds " in metrics
    assert "workstation_probe_timestamp_seconds " in metrics
    assert "private-canary" not in metrics
    assert not [path async for path in anyio.Path(tmp_path).glob(".probe-*")]
