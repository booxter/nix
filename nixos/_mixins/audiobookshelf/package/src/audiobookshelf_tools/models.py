from __future__ import annotations

from config_reconcile import Object
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, RootModel


class DesiredLibrary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    media_type: str = Field(alias="mediaType", pattern="^book$")
    provider: str = Field(min_length=1)
    icon: str = Field(min_length=1)
    settings: Object

    def safe_update_payload(self) -> Object:
        return self.model_dump(mode="json", exclude={"path", "media_type"})

    def creation_payload(self) -> Object:
        return {
            **self.safe_update_payload(),
            "folders": [{"fullPath": self.path}],
            "mediaType": self.media_type,
        }


class ReconcileSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    oidc: Object
    settings: Object
    libraries: tuple[DesiredLibrary, ...]


class CurrentSettings(RootModel[Object]):
    pass


class LibraryFolder(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    full_path: str = Field(validation_alias=AliasChoices("fullPath", "path"))


class CurrentLibrary(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    name: str
    folders: tuple[LibraryFolder, ...]
    media_type: str = Field(alias="mediaType")
    provider: str | None = None
    icon: str | None = None
    settings: Object


class CurrentLibraries(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    libraries: tuple[CurrentLibrary, ...]


class User(BaseModel):
    id: str
    username: str


class Users(BaseModel):
    users: tuple[User, ...]


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)

    name: str
    email: str
    users: tuple[str, ...] = Field(min_length=1)


class MailSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_min_length=1)

    host: str
    port: int = Field(ge=1, le=65535)
    secure: bool
    reject_unauthorized: bool = Field(alias="rejectUnauthorized")
    user: str
    password: str = Field(alias="pass")
    sender: str = Field(alias="fromAddress")
    devices: tuple[Device, ...] = Field(alias="ereaderDevices")
