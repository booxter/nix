from __future__ import annotations

from pathlib import Path

import bcrypt
from atomic_file_writes import write_text_atomic
from pydantic import BaseModel, ConfigDict, Field


class AuthenticationEnvironment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    system_user: str = Field(min_length=1, pattern=r"^[^\r\n=]+$")
    password_hash: str = Field(min_length=1, pattern=r"^[^\r\n]+$")
    api_key: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    system_secret: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")

    def render(self) -> str:
        return (
            f"WS_SYSTEM_USER={self.system_user}\nWS_SYSTEM_PASSWORD=ws_hash@:{self.password_hash}\n"
            f"WS_API_KEY={self.api_key}\nWS_SYSTEM_SECRET={self.system_secret}\n"
        )


def read_secret(path: Path) -> str:
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def hash_password(password: str, rounds: int = 12) -> str:
    # PHP rehashes $2b$ on login and saves a persistent password override.
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=rounds)).decode()
    return hashed.replace("$2b$", "$2y$", 1)


def clear_overrides(path: Path) -> None:
    managed = {"WS_SYSTEM_USER", "WS_SYSTEM_PASSWORD", "WS_API_KEY", "WS_SYSTEM_SECRET"}
    if not path.exists():
        return
    original = path.read_text()
    kept = "".join(
        line
        for line in original.splitlines(keepends=True)
        if line.partition("=")[0].strip() not in managed
    )
    if kept != original:
        write_text_atomic(path, kept, mode=0o600)


def render_authentication(
    *,
    system_user: str,
    password_file: Path,
    api_key_file: Path,
    system_secret_file: Path,
    output: Path,
) -> None:
    environment = AuthenticationEnvironment(
        system_user=system_user,
        password_hash=hash_password(read_secret(password_file)),
        api_key=read_secret(api_key_file),
        system_secret=read_secret(system_secret_file),
    )
    write_text_atomic(output, environment.render(), mode=0o400)
