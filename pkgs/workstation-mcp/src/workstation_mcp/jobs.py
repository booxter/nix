import codecs
import fcntl
import hashlib
import json
import subprocess
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from atomic_file_writes import atomic_path
from pydantic import BaseModel, Field
from workstation_mcp.commands import command_environment
from workstation_mcp.files import PAGE_SIZE


class JobError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Job(BaseModel):
    id: UUID
    cwd: Path
    state: Literal["queued", "running", "paused", "cancelled", "failed", "success"]
    exit_code: int | None = None


class Jobs(BaseModel):
    jobs: list[Job]
    next_cursor: UUID | None
    running: int
    queued: int
    oldest_wait_seconds: float


class Output(BaseModel):
    job: Job
    text: str
    next_offset: int
    eof: bool


class Queue(Protocol):
    def locked(self) -> AbstractContextManager[None]: ...
    def submit(self, argv: list[str], cwd: Path, request_id: UUID) -> Job: ...
    def jobs(self, cursor: UUID | None, limit: int) -> Jobs: ...
    def output(self, job_id: UUID, offset: int, limit: int) -> Output: ...
    def cancel(self, job_id: UUID) -> Job: ...


class Failed(BaseModel):
    code: int = Field(alias="Failed")


class Done(BaseModel):
    result: str | Failed | dict[str, str]


class Queued(BaseModel):
    enqueued_at: datetime


class Status(BaseModel):
    queued: Queued | None = Field(None, alias="Queued")
    done: Done | None = Field(None, alias="Done")
    running: object = Field(None, alias="Running")
    paused: object = Field(None, alias="Paused")
    stashed: object = Field(None, alias="Stashed")


class Task(BaseModel):
    id: int
    path: Path
    label: str | None
    status: Status

    def job(self, key: UUID) -> Job:
        job = Job(id=key, cwd=self.path, state="queued")
        status = self.status
        if status.done:
            result = status.done.result
            if result == "Success":
                job.state = "success"
                job.exit_code = 0
            elif result == "Killed":
                job.state = "cancelled"
            else:
                job.state = "failed"
                if isinstance(result, Failed):
                    job.exit_code = result.code
        elif status.running:
            job.state = "running"
        elif status.paused:
            job.state = "paused"
        elif status.stashed:
            job.state = "cancelled"
        return job


class State(BaseModel):
    tasks: dict[int, Task]


@dataclass(frozen=True)
class Pueue:
    config: Path
    storage: Path

    @contextmanager
    def locked(self) -> Iterator[None]:
        # Pueue reuses numeric IDs after cleanup. Serialize label lookup and
        # actions with submission, even across overlapping frontend processes.
        with (self.storage / "queue.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def command(self, *args: str) -> bytes:
        # Pueue saves the submitting client's environment in the queue.
        result = subprocess.run(
            ["pueue", "-c", str(self.config), *args],
            env=command_environment(),
            capture_output=True,
            timeout=10,
            check=True,
        )
        return result.stdout

    def tasks(self) -> dict[UUID, Task]:
        state = State.model_validate_json(self.command("status", "--json"))
        return {
            UUID(task.label.removeprefix("mcp-")): task
            for task in state.tasks.values()
            if task.label and task.label.startswith("mcp-")
        }

    def task(self, key: UUID) -> Task:
        task = self.tasks().get(key)
        if task is None:
            raise JobError("expired", "Job is unknown or no longer retained")
        return task

    def submit(self, argv: list[str], cwd: Path, request_id: UUID) -> Job:
        tasks = self.tasks()
        fingerprint = hashlib.sha256(json.dumps([str(cwd), argv]).encode()).hexdigest()
        receipt = self.storage / "requests" / str(request_id)
        # Persist before contacting the daemon. A crash in the gap must never
        # turn a retry into a second build, even after Pueue cleans its history.
        try:
            with atomic_path(receipt, create_only=True) as temporary:
                temporary.write_text(fingerprint)
        except FileExistsError:
            if receipt.read_text() != fingerprint:
                raise JobError("conflict", "Request ID already used for other work") from None
            if request_id not in tasks:
                raise JobError(
                    "unknown_submission", "Check queue history before retrying"
                ) from None
            return tasks[request_id].job(request_id)

        self.command(
            "add",
            "--escape",
            "--label",
            f"mcp-{request_id}",
            "--working-directory",
            str(cwd),
            "--",
            *argv,
        )
        return self.task(request_id).job(request_id)

    def jobs(self, cursor: UUID | None, limit: int) -> Jobs:
        if not 1 <= limit <= 100:
            raise JobError("invalid_range", "Choose a page size from 1 to 100")
        tasks = self.tasks()
        keys = sorted(key for key in tasks if cursor is None or key > cursor)
        queued = [
            task.status.queued.enqueued_at.timestamp()
            for task in tasks.values()
            if task.status.queued is not None
        ]
        return Jobs(
            jobs=[tasks[key].job(key) for key in keys[:limit]],
            next_cursor=keys[limit - 1] if len(keys) > limit else None,
            running=sum(task.status.running is not None for task in tasks.values()),
            queued=len(queued),
            oldest_wait_seconds=max(0, time.time() - min(queued)) if queued else 0,
        )

    def cancel(self, job_id: UUID) -> Job:
        task = self.task(job_id)
        # Stashing queued work prevents execution and keeps the label available
        # to resolve retries. If it started while stashing, stop it below.
        if task.job(job_id).state == "queued":
            self.command("stash", str(task.id))
            task = self.task(job_id)
        if task.job(job_id).state in ("running", "paused"):
            self.command("kill", str(task.id))
            task = self.task(job_id)
        return task.job(job_id)

    def output(self, job_id: UUID, offset: int, limit: int) -> Output:
        if offset < 0 or not 1 <= limit <= PAGE_SIZE:
            raise JobError("invalid_range", "Invalid log offset or page size")
        task = self.task(job_id)
        job = task.job(job_id)
        path = self.storage / "task_logs" / f"{task.id}.log"
        try:
            with path.open("rb") as stream:
                stream.seek(offset)
                data = stream.read(limit + 1)
        except FileNotFoundError:
            if task.status.done:
                raise JobError("expired", "Log is no longer retained") from None
            data = b""

        finished = job.state in ("success", "failed", "cancelled")
        eof = finished and len(data) <= limit
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        page = data[:limit]
        text = decoder.decode(page, final=eof)
        consumed = len(page) - len(decoder.getstate()[0])
        if not consumed and len(data) > limit:
            raise JobError("invalid_range", "Page too small for the next character")
        return Output(job=job, text=text, next_offset=offset + consumed, eof=eof)
