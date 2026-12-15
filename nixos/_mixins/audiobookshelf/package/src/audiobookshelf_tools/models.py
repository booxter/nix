from __future__ import annotations

import json
from importlib.resources import files
from typing import Annotated

from config_reconcile import Object
from jsonschema import Draft7Validator
from pydantic import AfterValidator, AliasChoices, BaseModel, ConfigDict, Field, RootModel

_definitions = json.loads(files(__package__).joinpath("schema.json").read_text())["definitions"]


def section(name: str) -> AfterValidator:
    validator = Draft7Validator(_definitions[name])

    def validate(value: Object) -> Object:
        if error := next(validator.iter_errors(value), None):
            # Never include input values from the mail credential in errors.
            raise ValueError(f"Invalid Audiobookshelf {name} setting at {error.json_path}")
        return value

    return AfterValidator(validate)


class DesiredLibrary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    media_type: str = Field(alias="mediaType", pattern="^book$")
    provider: str = Field(min_length=1)
    icon: str = Field(min_length=1)
    settings: Annotated[Object, section("library")]

    def safe_update_payload(self) -> Object:
        return self.model_dump(mode="json", exclude={"path", "media_type"})

    def creation_payload(self) -> Object:
        return {
            **self.safe_update_payload(),
            "folders": [{"fullPath": self.path}],
            "mediaType": self.media_type,
        }


class ReconcileSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    oidc: Annotated[Object, section("oidc")]
    settings: Annotated[Object, section("server")]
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


class MailSettings(RootModel[Annotated[Object, section("mail")]]):
    model_config = ConfigDict(hide_input_in_errors=True)
