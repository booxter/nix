"""Exercise the guest's HTTP endpoint from the tunnel account."""

import asyncio
import sys
from uuid import uuid4

from mcp import Client

SCRATCH = "/home/zoltar/scratch"
# A second execution would leave two lines, even if Pueue reused the job ID.
COMMAND = ["bash", "-ec", "id -un >> runs; cat runs; while ! test -f finish; do sleep 1; done"]


async def call(client, name, **args):
    result = await client.call_tool(name, args)
    assert not result.is_error, result.content
    return result.structured_content


async def submit(client, *argv, request_id=None):
    job = await call(
        client, "submit", cwd=SCRATCH, argv=argv, request_id=request_id or str(uuid4())
    )
    return job["id"]


async def wait(client, job, state):
    async with asyncio.timeout(30):
        while True:
            output = await call(client, "output", id=job)
            if output["job"]["state"] == state:
                return output["text"]
            await asyncio.sleep(0.2)


async def check_context(client, revision):
    context = await call(client, "context")
    assert context["revision"] == revision
    assert context["source"] == "/home/zoltar/src"
    assert context["scratch"] == SCRATCH
    assert "AGENTS.md" in context["instructions"]
    assert set(context["tools"]) == {tool.name for tool in (await client.list_tools()).tools}


async def check_shell(client):
    result = await call(client, "exec", cwd=SCRATCH, argv=["id", "-un"])
    assert result["stdout"] == "zoltar\n"
    denied = await call(client, "exec", cwd=SCRATCH, argv=["sudo", "-n", "id", "-u"])
    assert denied["exit_code"] != 0
    for path in ["/run/key", "/run/credentials/workstation-tunnel.service/runtime-key"]:
        result = await client.call_tool("read_file", {"cwd": SCRATCH, "path": path})
        assert result.is_error and result.structured_content["code"] == "permission_denied"

    result = await call(client, "exec", cwd=SCRATCH, argv=["head", "-c", "100000", "/dev/zero"])
    assert result["stdout_truncated"] and len(result["stdout"]) == 65536
    await call(client, "write_file", cwd=SCRATCH, path="sample", text="before\n", revision=None)
    patch = (
        "diff --git a/sample b/sample\n--- a/sample\n+++ b/sample\n@@ -1 +1 @@\n-before\n+after\n"
    )
    await call(client, "apply_patch", cwd=SCRATCH, patch=patch)
    assert (await call(client, "read_file", cwd=SCRATCH, path="sample"))["text"] == "after\n"


async def check_jobs(client, builder):
    job = await submit(client, "sleep", "300")
    await wait(client, job, "running")
    await call(client, "cancel", id=job)
    await wait(client, job, "cancelled")

    job = await submit(client, "git", "config", "user.name")
    assert await wait(client, job, "success") == "Zoltar\n"
    job = await submit(
        client, "bash", "-ec", "test -r ~/AGENTS.md && tokei --version && echo private-canary"
    )
    assert "private-canary" in await wait(client, job, "success")

    expression = (
        'derivation { name = "expected-failure"; system = builtins.currentSystem; '
        f'builder = "{builder}"; }}'
    )
    job = await submit(client, "nix-build", "--no-out-link", "--expr", expression)
    assert "expected-failure" in await wait(client, job, "failed")


async def resume(client, job):
    assert await submit(client, *COMMAND, request_id=job) == job
    assert job in {item["id"] for item in (await call(client, "jobs"))["jobs"]}
    await call(client, "exec", cwd=SCRATCH, argv=["touch", "finish"])
    assert await wait(client, job, "success") == "zoltar\n"
    assert (await call(client, "read_file", cwd=SCRATCH, path="runs"))["text"] == "zoltar\n"


async def main():
    async with Client("http://127.0.0.1:8000/mcp", mode="legacy") as client:
        match sys.argv[1:]:
            case ["revision", revision]:
                await check_context(client, revision)
            case ["offline"]:
                result = await client.call_tool("jobs", {})
                assert result.is_error and result.structured_content["code"] == "queue_unavailable"
            case ["exercise", builder]:
                await check_shell(client)
                await check_jobs(client, builder)
                job = await submit(client, *COMMAND)
                await wait(client, job, "running")
                print(job)
            case ["resume", job]:
                await resume(client, job)
            case _:
                raise ValueError(sys.argv)


asyncio.run(main())
