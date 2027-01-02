import codecs
import fcntl
import hashlib
import json
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from atomic_file_writes import atomic_path
from pydantic import BaseModel, Field
from zoltar_mcp.commands import command_environment
from zoltar_mcp.files import PAGE_SIZE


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
        elif status.running is not None:
            job.state = "running"
        elif status.paused is not None:
            job.state = "paused"
        elif status.stashed is not None:
            job.state = "cancelled"
        return job


class State(BaseModel):
    tasks: dict[int, Task]


@dataclass(frozen=True)
class Pueue:
    config: Path
    storage: Path

    @contextmanager
    def _locked(self) -> Iterator[None]:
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
        tasks = {}
        for task in state.tasks.values():
            if not task.label or not task.label.startswith("mcp-"):
                continue
            try:
                key = UUID(task.label.removeprefix("mcp-"))
            except ValueError:
                continue
            if task.label == f"mcp-{key}":
                tasks[key] = task
        return tasks

    def task(self, key: UUID) -> Task:
        task = self.tasks().get(key)
        if task is None:
            raise JobError("expired", "Job is unknown or no longer retained")
        return task

    def submit(self, argv: list[str], cwd: Path, request_id: UUID) -> Job:
        fingerprint = hashlib.sha256(json.dumps([str(cwd), argv]).encode()).hexdigest()
        receipt = self.storage / "requests" / str(request_id)
        with self._locked():
            # A retry must still work after a job moves or removes its checkout.
            if receipt.exists():
                if receipt.read_text() != fingerprint:
                    raise JobError("conflict", "Request ID already used for other work")
                task = self.tasks().get(request_id)
                if task is None:
                    raise JobError("unknown_submission", "Check queue history before retrying")
                return task.job(request_id)

            if not cwd.is_absolute() or not cwd.is_dir():
                raise JobError("invalid_cwd", "Expected an existing absolute directory")
            if request_id in self.tasks():
                raise JobError("conflict", "Request ID already exists in the queue")

            # Persist before enqueueing so an interrupted submission cannot replay.
            with atomic_path(receipt, create_only=True) as temporary:
                temporary.write_text(fingerprint)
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
        with self._locked():
            task = self.task(job_id)
            # Stash to preserve the label for retries. Recheck in case the job started.
            if task.status.queued is not None:
                self.command("stash", str(task.id))
                task = self.task(job_id)
            if task.status.running is not None or task.status.paused is not None:
                self.command("kill", str(task.id))
                task = self.task(job_id)
            return task.job(job_id)

    def output(self, job_id: UUID, offset: int, limit: int) -> Output:
        if not 0 <= offset < 2**63 or not 1 <= limit <= PAGE_SIZE:
            raise JobError("invalid_range", "Invalid log offset or page size")
        with self._locked():
            task = self.task(job_id)
            data = self._read_log(task, offset, limit)
        job = task.job(job_id)
        finished = job.state in ("success", "failed", "cancelled")
        eof = finished and len(data) <= limit
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        page = data[:limit]
        text = decoder.decode(page, final=eof)
        consumed = len(page) - len(decoder.getstate()[0])
        if not consumed and len(data) > limit:
            raise JobError("invalid_range", "Page too small for the next character")
        return Output(job=job, text=text, next_offset=offset + consumed, eof=eof)

    def _read_log(self, task: Task, offset: int, limit: int) -> bytes:
        path = self.storage / "task_logs" / f"{task.id}.log"
        try:
            with path.open("rb") as stream:
                stream.seek(offset)
                return stream.read(limit + 1)
        except FileNotFoundError:
            if task.status.done:
                raise JobError("expired", "Log is no longer retained") from None
            return b""
