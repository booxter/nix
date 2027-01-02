"""Select startup defaults before replacing this process with the real Codex CLI."""

import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError


class Model(BaseModel):
    slug: str


class Catalog(BaseModel):
    models: list[Model]


class Runtime(Protocol):
    def catalog(self) -> Catalog | None: ...

    def launch(self, arguments: Sequence[str]) -> None: ...


@dataclass(frozen=True)
class CodexRuntime:
    command: tuple[str, ...]
    timeout: float = 5

    def catalog(self) -> Catalog | None:
        try:
            result = subprocess.run(
                [*self.command, "debug", "models"],
                capture_output=True,
                check=True,
                timeout=self.timeout,
            )
            return Catalog.model_validate_json(result.stdout)
        except (OSError, subprocess.SubprocessError, ValidationError):
            return None

    def launch(self, arguments: Sequence[str]) -> None:
        os.execv(self.command[0], [*self.command, *arguments])


def has_explicit_settings(arguments: Sequence[str]) -> bool:
    """Preserve deliberate settings without interpreting Codex's command structure."""
    explicit_options = {
        "--model",
        "--config",
        "--profile",
        "--remote",
        "--oss",
        "--local-provider",
        "--help",
        "--version",
        "-h",
        "-V",
    }
    for argument in arguments:
        if argument == "--":
            break
        option = argument.split("=", 1)[0]
        if option in explicit_options or argument.startswith(("-m", "-c", "-p")):
            return True
    return False


def launch(arguments: Sequence[str], preferred_model: str, runtime: Runtime) -> None:
    if has_explicit_settings(arguments):
        runtime.launch(arguments)
        return

    catalog = runtime.catalog()
    if catalog is not None and any(model.slug == preferred_model for model in catalog.models):
        runtime.launch(["--model", preferred_model, *arguments])
    else:
        print("codex: preferred model unavailable; using configured defaults", file=sys.stderr)
        runtime.launch(arguments)


def main() -> None:
    executable, preferred_model, *arguments = sys.argv[1:]
    launch(arguments, preferred_model, CodexRuntime((executable,)))
