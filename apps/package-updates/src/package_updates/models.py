from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PackageTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    attr: str = Field(min_length=1)
    system: str = "x86_64-linux"
    files: tuple[str, ...] = ()
    nix_update_args: tuple[str, ...] = Field(default=(), alias="nixUpdateArgs")


class PackageTargets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: tuple[PackageTarget, ...]


class ModuleTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attr: str = Field(min_length=1)
    system: Literal["x86_64-linux", "aarch64-darwin"]
    directory: str = Field(min_length=1)
    hash_file: str = "default.nix"


class ModuleTargets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: tuple[ModuleTarget, ...]
