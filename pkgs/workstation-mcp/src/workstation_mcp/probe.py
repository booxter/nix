import argparse
import shutil
import time
from contextlib import closing, suppress
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from uuid import uuid4

import anyio
from atomic_file_writes import write_bytes_atomic
from mcp import Client
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from workstation_mcp import Context
from workstation_mcp.commands import CommandResult
from workstation_mcp.jobs import Jobs

COMPONENTS = ("initialize", "discovery", "context", "exec", "workspace", "nix", "queue")


async def command(client: Client, cwd: str, *argv: str) -> bool:
    result = await client.call_tool("exec", {"argv": argv, "cwd": cwd, "timeout_seconds": 5})
    if result.is_error:
        return False
    run = CommandResult.model_validate(result.structured_content)
    return run.exit_code == 0 and not run.timed_out


async def writable(client: Client, cwd: str) -> bool:
    name = f".probe-{uuid4()}"
    result = await client.call_tool(
        "write_file", {"cwd": cwd, "path": name, "text": "ok", "revision": None}
    )
    return not result.is_error and await command(client, cwd, "unlink", name)


async def queue_metrics(client: Client, registry: CollectorRegistry) -> bool:
    result = await client.call_tool("jobs", {"limit": 1})
    if result.is_error:
        return False
    queue = Jobs.model_validate(result.structured_content)
    Gauge("workstation_jobs_running", "Running jobs", registry=registry).set(queue.running)
    Gauge("workstation_jobs_queued", "Waiting jobs", registry=registry).set(queue.queued)
    Gauge("workstation_jobs_oldest_wait_seconds", "Longest current wait", registry=registry).set(
        queue.oldest_wait_seconds
    )
    return True


def tunnel_ready(port: int) -> bool:
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
        try:
            connection.request("GET", "/readyz")
            return connection.getresponse().status == 200
        except (HTTPException, OSError):
            return False


async def probe(client: Client, logs: Path, ready: bool) -> bytes:
    started = time.monotonic()
    registry = CollectorRegistry()
    status = Gauge(
        "workstation_probe_success", "Local workstation checks", ["check"], registry=registry
    )
    status.labels("tunnel").set(ready)
    for component in COMPONENTS:
        status.labels(component).set(0)

    # A broken session can raise an exception group containing response bodies.
    # Publish only the completed checks, never the exception or tool payload.
    with suppress(ExceptionGroup, TimeoutError, OSError, ValueError):
        with anyio.fail_after(25):
            async with client:
                status.labels("initialize").set(1)
                tools = {tool.name for tool in (await client.list_tools()).tools}
                status.labels("discovery").set({"context", "exec", "jobs", "write_file"} <= tools)
                status.labels("queue").set(await queue_metrics(client, registry))
                context = await client.call_tool("context")
                if not context.is_error:
                    cwd = Context.model_validate(context.structured_content).scratch
                    status.labels("context").set(1)
                    status.labels("exec").set(await command(client, cwd, "true"))
                    status.labels("workspace").set(await writable(client, cwd))
                    status.labels("nix").set(
                        await command(
                            client,
                            cwd,
                            "nix",
                            "--extra-experimental-features",
                            "nix-command",
                            "store",
                            "ping",
                            "--store",
                            "daemon",
                        )
                    )

    usage = shutil.disk_usage(logs)
    Gauge("workstation_job_log_used_bytes", "Log filesystem usage", registry=registry).set(
        usage.used
    )
    Gauge("workstation_job_log_free_bytes", "Log filesystem available", registry=registry).set(
        usage.free
    )
    Gauge("workstation_probe_duration_seconds", "Probe runtime", registry=registry).set(
        time.monotonic() - started
    )
    Gauge(
        "workstation_probe_timestamp_seconds", "Last completed probe", registry=registry
    ).set_to_current_time()
    return generate_latest(registry)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("port", type=int)
    parser.add_argument("health_port", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    client = Client(f"http://127.0.0.1:{args.port}/mcp", mode="legacy")
    logs = Path("/var/lib/workstation-jobs/task_logs")
    metrics = anyio.run(probe, client, logs, tunnel_ready(args.health_port))
    write_bytes_atomic(args.output, metrics, mode=0o644)
