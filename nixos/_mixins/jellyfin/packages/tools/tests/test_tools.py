from __future__ import annotations

import io
import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import pytest
from jellyfin_tools.cli import run_backup, run_check
from jellyfin_tools.service import JellyfinServiceError, create_backup_artifact
from jellyfin_tools.systemd import active_state

Response = tuple[int, object]
CHECKED_AT = datetime(2026, 11, 28, 2, 17, 31, tzinfo=UTC)


@dataclass
class ApiState:
    sessions: list[Response] = field(default_factory=lambda: [(200, [])])
    tasks: Response = (200, [])
    backup_response: Response = (200, {})
    authorizations: list[str | None] = field(default_factory=list)
    backup_payloads: list[dict[str, object]] = field(default_factory=list)

    @staticmethod
    def next_response(responses: list[Response]) -> Response:
        return responses.pop(0) if len(responses) > 1 else responses[0]


@contextmanager
def api_server(state: ApiState) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state.authorizations.append(self.headers.get("Authorization"))
            if urlsplit(self.path).path == "/Sessions":
                response = state.next_response(state.sessions)
            elif urlsplit(self.path).path == "/ScheduledTasks":
                response = state.tasks
            else:
                response = (404, {"error": "not found"})
            self.respond(*response)

        def do_POST(self) -> None:
            state.authorizations.append(self.headers.get("Authorization"))
            length = int(self.headers.get("Content-Length", "0"))
            payload = cast(
                dict[str, object],
                json.loads(self.rfile.read(length) or b"{}"),
            )
            if urlsplit(self.path).path == "/Backup/Create":
                state.backup_payloads.append(payload)
                response = state.backup_response
            else:
                response = (404, {"error": "not found"})
            self.respond(*response)

        def respond(self, status: int, body: object) -> None:
            encoded = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@dataclass
class JellyfinUnit:
    active: bool

    def is_active(self, unit_name: str) -> bool:
        assert unit_name == "jellyfin.service"
        return self.active


def api_key(tmp_path: Path) -> Path:
    path = tmp_path / "api-key"
    path.write_text("jellyfin-key\n", encoding="utf-8")
    return path


def check(base_url: str, key: Path, stderr: io.StringIO, *, active: bool = True) -> bool:
    return run_check(
        [
            "--url",
            base_url,
            "--api-key-file",
            str(key),
            "--task",
            "LanguageTagsSetsRefreshLibraryTask",
        ],
        JellyfinUnit(active),
        now=CHECKED_AT,
        stderr=stderr,
    )


def test_inactive_jellyfin_does_not_require_api_credentials(tmp_path: Path) -> None:
    assert check("http://127.0.0.1:1", tmp_path / "missing", io.StringIO(), active=False)


def test_playback_blocks_only_the_current_check(tmp_path: Path) -> None:
    sessions = [
        {"UserName": "Alice", "NowPlayingItem": {"Name": "A Film"}},
        {
            "UserName": "Bob",
            "NowPlayingItem": {"Name": "An Episode"},
            "PlayState": {"IsPaused": True},
        },
        {"UserName": "Idle"},
    ]
    state = ApiState(sessions=[(200, sessions), (200, [])])
    stderr = io.StringIO()
    with api_server(state) as base_url:
        key = api_key(tmp_path)
        assert not check(base_url, key, stderr)
        assert check(base_url, key, stderr)

    output = stderr.getvalue()
    assert "2 active Jellyfin playback session(s)" in output
    assert "Alice: A Film (playing)" in output
    assert "Bob: An Episode (paused)" in output
    assert all(
        authorization is not None and 'Token="jellyfin-key"' in authorization
        for authorization in state.authorizations
    )


def test_only_active_guarded_tasks_hold_maintenance(tmp_path: Path) -> None:
    key = api_key(tmp_path)
    state = ApiState()
    scan = {"Key": "LanguageTagsSetsRefreshLibraryTask", "Id": "scan"}
    other = {"Key": "Other", "Id": "other", "State": "Running"}
    with api_server(state) as url:
        state.tasks = (200, [other])
        assert check(url, key, io.StringIO())
        for status in ("Running", "Cancelling", "Idle"):
            state.tasks = (200, [other, scan | {"State": status}])
            stderr = io.StringIO()
            assert check(url, key, stderr) == (status == "Idle")
            if status != "Idle":
                assert scan["Key"] in stderr.getvalue()


@pytest.mark.parametrize("response", [(503, {}), (200, [{"Key": "missing state"}])])
def test_unavailable_task_state_blocks_maintenance(tmp_path: Path, response: Response) -> None:
    with api_server(ApiState(tasks=response)) as url:
        assert not check(url, api_key(tmp_path), io.StringIO())


def test_invalid_sessions_block_maintenance(tmp_path: Path) -> None:
    state = ApiState(sessions=[(200, {"not": "a list"})])
    stderr = io.StringIO()
    with api_server(state) as base_url:
        assert not check(base_url, api_key(tmp_path), stderr)
    assert "invalid sessions" in stderr.getvalue()


@pytest.mark.parametrize(
    ("is_paused", "paused_for", "holds_maintenance"),
    [
        (True, None, True),
        (True, timedelta(minutes=59, seconds=59), True),
        (True, timedelta(minutes=60), False),
        (True, timedelta(hours=8), False),
        (False, timedelta(hours=8), True),
        (True, timedelta(minutes=-5), True),
    ],
)
def test_maintenance_hold_expires_only_for_long_pauses(
    tmp_path: Path,
    is_paused: bool,
    paused_for: timedelta | None,
    holds_maintenance: bool,
) -> None:
    last_paused_date = None if paused_for is None else (CHECKED_AT - paused_for).isoformat()
    state = ApiState(
        sessions=[
            (
                200,
                [
                    {
                        "UserName": "Ihar",
                        "NowPlayingItem": {"Name": "A Film"},
                        "PlayState": {"IsPaused": is_paused},
                        "LastPausedDate": last_paused_date,
                    }
                ],
            ),
            (200, []),
        ]
    )
    with api_server(state) as base_url:
        assert check(base_url, api_key(tmp_path), io.StringIO()) is not holds_maintenance


def create_archive(directory: Path, name: str, timestamp: int) -> Path:
    path = directory / name
    path.write_bytes(name.encode())
    os.utime(path, ns=(timestamp, timestamp))
    return path


def test_backup_uses_native_client_and_prunes_both_directories(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    staging_dir = tmp_path / "staging"
    source_dir.mkdir()
    staging_dir.mkdir()
    for index in range(3):
        create_archive(source_dir, f"jellyfin-backup-old-{index}.zip", index + 1)
    for index in range(8):
        create_archive(staging_dir, f"jellyfin-backup-old-{index}.zip", index + 1)
    created = create_archive(source_dir, "jellyfin-backup-new.zip", 100)
    state = ApiState(backup_response=(200, {"Path": str(created)}))

    with api_server(state) as base_url:
        destination = run_backup(
            [
                "--url",
                base_url,
                "--api-key-file",
                str(api_key(tmp_path)),
                "--source-dir",
                str(source_dir),
                "--staging-dir",
                str(staging_dir),
                "--keep-staging",
                "7",
                "--keep-source",
                "1",
            ]
        )

    assert destination.read_bytes() == created.read_bytes()
    assert destination.stat().st_mode & 0o777 == 0o640
    assert len(tuple(staging_dir.glob("jellyfin-backup-*.zip"))) == 7
    assert tuple(source_dir.glob("jellyfin-backup-*.zip")) == (created,)
    assert state.backup_payloads == [
        {
            "database": True,
            "metadata": False,
            "subtitles": False,
            "trickplay": False,
        }
    ]


def test_backup_rejects_paths_outside_source_directory(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    staging_dir = tmp_path / "staging"
    source_dir.mkdir()
    staging_dir.mkdir()
    outside = create_archive(tmp_path, "jellyfin-backup-outside.zip", 1)

    with pytest.raises(JellyfinServiceError, match="valid archive path"):
        create_backup_artifact(
            lambda: outside,
            source_dir=source_dir,
            staging_dir=staging_dir,
            keep_staging=7,
            keep_source=1,
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    [(b"active", True), ("active", True), (b"inactive", False)],
)
def test_active_state(value: bytes | str, expected: bool) -> None:
    assert active_state(value) is expected
