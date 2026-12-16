from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel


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


class OpenApiSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(pattern=r"^https://.+\{tag\}")
    hash: str = Field(min_length=1)


class PrefetchedFile(BaseModel):
    store_path: str = Field(alias="storePath", min_length=1)
    hash: str = Field(min_length=1)


class OciPin(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    image: str = Field(min_length=1)
    tag: str = Field(min_length=1)
    digest: str = Field(min_length=1)
    hash: str = Field(min_length=1)
    tag_regex: str = Field(
        default=r"^[0-9]+\.[0-9]+\.[0-9]+$",
        alias="tagRegex",
    )
    changelog: str = ""
    openapi: OpenApiSource | None = None


class OciPins(RootModel[dict[str, OciPin]]):
    pass


class OciTarget(OciPin):
    path: str = Field(min_length=1)


class OciTargets(RootModel[dict[str, OciTarget]]):
    def editable(self) -> OciPins:
        return OciPins(
            {
                name: OciPin.model_validate(pin.model_dump(exclude={"path"}))
                for name, pin in self.root.items()
            }
        )


class PrefetchedImage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    image_digest: str = Field(alias="imageDigest", min_length=1)
    hash: str = Field(min_length=1)


class SkopeoTags(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    tags: tuple[str, ...] = Field(alias="Tags")


class ImageLabels(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    labels: dict[str, str] = Field(default_factory=dict, alias="Labels")


class ImageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    config: ImageLabels = Field(default_factory=ImageLabels)
    labels: dict[str, str] = Field(default_factory=dict, alias="Labels")

    def merged_labels(self) -> dict[str, str]:
        return self.labels | self.config.labels
