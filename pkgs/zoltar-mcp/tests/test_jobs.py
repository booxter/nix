import json
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import anyio
import pytest
from mcp import Client
from zoltar_mcp.commands import LocalRunner
from zoltar_mcp.files import LocalFiles
from zoltar_mcp.jobs import Pueue
from zoltar_mcp.probe import probe
from zoltar_mcp.server import Generation, server

pytestmark = pytest.mark.anyio


@pytest.fixture
def queue(tmp_path: Path) -> Iterator[Pueue]:
    # Keep the socket path below the Unix limit even in a long Nix build directory.
    with TemporaryDirectory(dir=".") as runtime:
        config = tmp_path / "pueue.yml"
        shared = {
            "pueue_directory": str(tmp_path),
            "runtime_directory": runtime,
            "unix_socket_path": str(Path(runtime, "control.sock")),
        }
        config.write_text(json.dumps({"shared": shared}))
        backend = Pueue(config, tmp_path)
        with subprocess.Popen(["pueued", "-c", config]) as daemon:
            try:
                deadline = time.monotonic() + 10
                while not Path(runtime, "control.sock").exists():
                    assert daemon.poll() is None and time.monotonic() < deadline
                    time.sleep(0.05)
                yield backend
            finally:
                daemon.terminate()


def frontend(queue: Pueue) -> Client:
    app = server(Generation(queue.storage / "context.json"), LocalRunner(), LocalFiles(), queue)
    return Client(app, mode="legacy")


async def wait_for(client: Client, key: str, state: str) -> None:
    with anyio.fail_after(10):
        while True:
            result = await client.call_tool("jobs")
            assert not result.is_error, result.content
            jobs = result.structured_content["jobs"]
            if any(job["id"] == key and job["state"] == state for job in jobs):
                return
            await anyio.sleep(0.05)


async def test_reconnect_and_cancel(queue: Pueue) -> None:
    key = str(uuid4())
    args = {"argv": ["sleep", "60"], "cwd": str(queue.storage), "request_id": key}
    async with frontend(queue) as client:
        result = await client.call_tool("submit", args)
        assert not result.is_error, result.content
        await wait_for(client, key, "running")

    async with frontend(queue) as client:
        retry = await client.call_tool("submit", args)
        assert retry.structured_content["state"] == "running"
        conflict = await client.call_tool("submit", {**args, "argv": ["false"]})
        assert conflict.structured_content["code"] == "conflict"
        assert len((await client.call_tool("jobs")).structured_content["jobs"]) == 1

        queued = str(uuid4())
        await client.call_tool("submit", {**args, "request_id": queued})
        async with frontend(queue) as observer:
            page = (await observer.call_tool("jobs", {"limit": 1})).structured_content
            assert page["running"] == page["queued"] == 1
            assert page["oldest_wait_seconds"] > 0
        await client.call_tool("cancel", {"id": queued})
        await wait_for(client, queued, "cancelled")
        await client.call_tool("cancel", {"id": key})
        await wait_for(client, key, "cancelled")
        again = await client.call_tool("cancel", {"id": key})
        assert again.structured_content["state"] == "cancelled"
    metrics = (await probe(frontend(queue), queue.storage, True)).decode()
    assert "zoltar_jobs_running 0" in metrics
    assert "zoltar_jobs_queued 0" in metrics
    assert "zoltar_jobs_oldest_wait_seconds 0" in metrics
    assert key not in metrics and "sleep" not in metrics


async def test_retry_after_checkout_removed(queue: Pueue) -> None:
    cwd = anyio.Path(queue.storage, "checkout")
    key = str(uuid4())
    args = {"argv": ["true"], "cwd": str(cwd), "request_id": key}
    async with frontend(queue) as client:
        missing = await client.call_tool("submit", args)
        assert missing.structured_content["code"] == "invalid_cwd"
        await cwd.mkdir()
        await client.call_tool("submit", args)
        await wait_for(client, key, "success")
        await cwd.rmdir()

        retry = await client.call_tool("submit", args)
        assert retry.structured_content["state"] == "success"


async def test_log_offsets_count_bytes_and_reject_redirects(queue: Pueue) -> None:
    key = str(uuid4())
    args = {"argv": ["printf", r"\377x"], "cwd": str(queue.storage), "request_id": key}
    async with frontend(queue) as client:
        await client.call_tool("submit", args)
        await wait_for(client, key, "success")
        first = await client.call_tool("output", {"id": key, "limit": 1})
        assert first.structured_content["text"] == "�"
        assert first.structured_content["next_offset"] == 1
        last = await client.call_tool("output", {"id": key, "offset": 1})
        assert last.structured_content["text"] == "x"

        logs = anyio.Path(queue.storage, "task_logs")
        [log] = [path async for path in logs.glob("*.log")]
        await log.unlink()
        await log.symlink_to(queue.config)
        redirected = await client.call_tool("output", {"id": key})
        assert redirected.structured_content["code"] == "invalid_path"


async def test_results_and_paging(queue: Pueue) -> None:
    await anyio.to_thread.run_sync(queue.command, "add", "--label", "mcp-manual", "--", "true")
    key = str(uuid4())
    failed = str(uuid4())
    args = {"argv": ["printf", "a🍐$HOME"], "cwd": str(queue.storage), "request_id": key}
    async with frontend(queue) as client:
        await client.call_tool("submit", args)
        await client.call_tool("submit", {**args, "request_id": failed, "argv": ["false"]})
        await wait_for(client, key, "success")
        await wait_for(client, failed, "failed")
        first = (await client.call_tool("jobs", {"limit": 1})).structured_content
        last = (await client.call_tool("jobs", {"cursor": first["next_cursor"]})).structured_content
        jobs = {job["id"]: job for job in first["jobs"] + last["jobs"]}
        assert jobs[failed]["exit_code"] == 1
        assert jobs[key]["cwd"] == str(queue.storage)
        assert last["next_cursor"] is None
        invalid = await client.call_tool("output", {"id": key, "offset": 2**70})
        assert invalid.structured_content["code"] == "invalid_range"
        page = (await client.call_tool("output", {"id": key, "limit": 3})).structured_content
        assert page["text"] == "a" and not page["eof"]
        rest = await client.call_tool("output", {"id": key, "offset": page["next_offset"]})
        assert rest.structured_content["text"] == "🍐$HOME"
        assert rest.structured_content["eof"]
        metrics = (await probe(frontend(queue), queue.storage, True)).decode()
        assert 'zoltar_probe_success{check="queue"} 1' in metrics
        assert "zoltar_jobs_running 0" in metrics

        await anyio.to_thread.run_sync(queue.command, "clean")
        retry = await client.call_tool("submit", args)
        assert retry.structured_content["code"] == "unknown_submission"
        await client.call_tool("submit", {**args, "request_id": str(uuid4())})
        expired = await client.call_tool("output", {"id": key})
        assert expired.structured_content["code"] == "expired"
