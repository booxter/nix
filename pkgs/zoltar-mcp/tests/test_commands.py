import errno
import os
from pathlib import Path

import anyio
import pytest
from mcp import Client

pytestmark = pytest.mark.anyio


async def test_command_environment(client: Client, tmp_path: Path) -> None:
    result = await client.call_tool("exec", {"argv": ["env"], "cwd": str(tmp_path)})
    environment = result.structured_content["stdout"]
    assert "PATH=" in environment
    assert "SSH_AUTH_SOCK=" not in environment
    assert "CONTROL_PLANE_API_KEY=" not in environment


async def test_literal_arguments_and_separate_streams(client: Client, tmp_path: Path) -> None:
    await anyio.Path(tmp_path, "$HOME").write_text("x" * 300000)
    result = await client.call_tool(
        "exec", {"argv": ["cat", "$HOME", "missing"], "cwd": str(tmp_path), "timeout_seconds": 600}
    )
    assert not result.is_error
    output = result.structured_content
    assert output["exit_code"] == 1
    assert not output["timed_out"]
    assert output["stdout"] == "x" * 65536
    assert output["stdout_truncated"]
    assert "missing" in output["stderr"]
    assert not output["stderr_truncated"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"cwd": "."}, "invalid_cwd"),
        ({"cwd": "/no/such/directory"}, "invalid_cwd"),
        ({"argv": []}, "invalid_command"),
        ({"argv": ["/"]}, "permission_denied"),
        ({"timeout_seconds": 601}, "invalid_timeout"),
        ({}, "not_found"),
    ],
)
async def test_invalid_request(
    client: Client, tmp_path: Path, change: dict[str, object], code: str
) -> None:
    args = {"cwd": str(tmp_path), "argv": ["./missing"], **change}
    result = await client.call_tool("exec", args)
    assert result.is_error
    assert result.structured_content["code"] == code


async def test_timeout_stops_child(client: Client, tmp_path: Path) -> None:
    # Keep cat in its parent's process group and block it on a named pipe.
    pipe = tmp_path / "input"
    os.mkfifo(pipe)
    result = await client.call_tool(
        "exec",
        {
            "argv": ["timeout", "--foreground", "60", "cat", "missing", "input"],
            "cwd": str(tmp_path),
            "timeout_seconds": 1,
        },
        read_timeout_seconds=10,
    )
    assert result.structured_content["timed_out"]
    assert "missing" in result.structured_content["stderr"]

    # A surviving reader would let this nonblocking open succeed.
    with pytest.raises(OSError) as error:
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
    assert error.value.errno == errno.ENXIO
