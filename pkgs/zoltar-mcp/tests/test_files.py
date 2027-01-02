import asyncio
from pathlib import Path

import anyio
import pygit2
import pytest
from mcp import Client

pytestmark = pytest.mark.anyio


async def test_unicode_pages(client: Client, tmp_path: Path) -> None:
    target = {"path": "text", "cwd": str(tmp_path)}
    create = {**target, "text": "a🍐b", "revision": None}
    written = await client.call_tool("write_file", create)
    revision = written.structured_content["revision"]
    assert (await client.call_tool("write_file", create)).structured_content["code"] == "stale"

    first = await client.call_tool("read_file", {**target, "limit": 4})
    assert first.structured_content == {
        "text": "a",
        "revision": revision,
        "next_offset": 1,
        "eof": False,
    }
    last = await client.call_tool("read_file", {**target, "offset": 1})
    assert last.structured_content == {
        "text": "🍐b",
        "revision": revision,
        "next_offset": 6,
        "eof": True,
    }
    for offset, limit in [(2, 4), (1, 3), (0, 65537), (7, 1)]:
        result = await client.call_tool("read_file", {**target, "offset": offset, "limit": limit})
        assert result.structured_content["code"] == "invalid_range"


async def test_concurrent_replacements(client: Client, tmp_path: Path) -> None:
    target = {"path": "file", "cwd": str(tmp_path)}
    initial = await client.call_tool("write_file", {**target, "text": "before", "revision": None})
    revision = initial.structured_content["revision"]
    attempts = await asyncio.gather(
        *(
            client.call_tool("write_file", {**target, "revision": revision, "text": text})
            for text in ("left", "right")
        )
    )
    assert [r.structured_content["code"] for r in attempts if r.is_error] == ["stale"]
    winner = next(r for r in attempts if not r.is_error)
    current = await client.call_tool("read_file", target)
    assert current.structured_content["revision"] == winner.structured_content["revision"]


async def test_patch_preserves_dirty_checkout(client: Client, tmp_path: Path) -> None:
    repo = pygit2.init_repository(tmp_path)
    path = anyio.Path(tmp_path, "notes")
    await path.write_text("original\n")
    repo.index.add("notes")
    repo.index.write()
    await path.write_text("edited\n")
    await path.chmod(0o750)
    patch = """diff --git a/notes b/notes
--- a/notes
+++ b/notes
@@ -1 +1 @@
-edited
+updated
"""
    args = {"cwd": str(tmp_path), "patch": patch}
    result = await client.call_tool("apply_patch", args)
    assert not result.is_error, result.content
    assert await path.read_text() == "updated\n"
    assert (await path.stat()).st_mode & 0o777 == 0o750
    staged = repo[repo.index["notes"].id]
    assert isinstance(staged, pygit2.Blob)
    assert staged.data == b"original\n"
    stale = await client.call_tool("apply_patch", args)
    assert stale.structured_content["code"] == "stale"
    assert await path.read_text() == "updated\n"


async def test_protected_file(client: Client, tmp_path: Path) -> None:
    path = anyio.Path(tmp_path, "private")
    await path.write_text("protected")
    target = {"cwd": str(tmp_path), "path": "private"}
    initial = await client.call_tool("read_file", target)
    await path.chmod(0)
    read = await client.call_tool("read_file", target)
    assert read.structured_content["code"] == "permission_denied"
    revision = initial.structured_content["revision"]
    write = await client.call_tool(
        "write_file", {**target, "revision": revision, "text": "replacement"}
    )
    assert write.structured_content["code"] == "permission_denied"
    await path.chmod(0o600)
    assert await path.read_text() == "protected"


async def test_replace_rejects_symlink(client: Client, tmp_path: Path) -> None:
    target = anyio.Path(tmp_path, "target")
    link = anyio.Path(tmp_path, "link")
    await target.write_text("before")
    await link.symlink_to(target)
    args = {"cwd": str(tmp_path), "path": "link"}
    initial = await client.call_tool("read_file", args)
    result = await client.call_tool(
        "write_file", {**args, "revision": initial.structured_content["revision"], "text": "after"}
    )
    assert result.structured_content["code"] == "invalid_path"
    assert await link.is_symlink()
    assert await target.read_text() == "before"


async def test_file_errors(client: Client, tmp_path: Path) -> None:
    target = {"path": "file", "cwd": str(tmp_path)}
    path = anyio.Path(tmp_path, "file")
    missing = await client.call_tool("read_file", target)
    assert missing.structured_content["code"] == "not_found"
    for data, code in [(b"\0", "binary"), (b"\xff", "binary"), (b"x" * 8388609, "too_large")]:
        await path.write_bytes(data)
        result = await client.call_tool("read_file", target)
        assert result.structured_content["code"] == code
    invalid = await client.call_tool("apply_patch", {"cwd": str(tmp_path), "patch": "invalid"})
    assert invalid.structured_content["code"] == "invalid_patch"
