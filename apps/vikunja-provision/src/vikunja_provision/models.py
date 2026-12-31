from __future__ import annotations

from typing import Annotated

from pydantic import (
    AliasChoices,
    AnyHttpUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    RootModel,
    SecretStr,
    field_validator,
)


class ProvisionError(Exception):
    """An actionable error safe to show without disclosing credentials."""


class DeclarationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BotSpec(DeclarationModel):
    username: str = Field(pattern=r"^bot-[a-zA-Z0-9_.-]+$")
    name: str


class TokenSpec(DeclarationModel):
    title: str = Field(min_length=1)
    permissions: dict[str, list[str]]
    expires_at: AwareDatetime

    @field_validator("permissions")
    @classmethod
    def require_mcp_access(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        if "access" not in value.get("mcp", []):
            raise ValueError("permissions must include mcp.access")

        return value


class SopsTarget(DeclarationModel):
    realm: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    key: str = Field(min_length=1)


class SopsState(SopsTarget):
    host: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


class Declaration(DeclarationModel):
    server: AnyHttpUrl
    owner: BotSpec | Annotated[str, Field(min_length=1)]
    token: TokenSpec
    state: SopsState
    seats: dict[Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")], SopsTarget] = Field(
        default_factory=dict
    )

    @field_validator("server")
    @classmethod
    def require_secure_server(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username or value.password or value.query or value.fragment:
            raise ValueError("server must not contain credentials, a query, or a fragment")

        if value.scheme != "https" and value.host not in {"localhost", "127.0.0.1", "[::1]"}:
            raise ValueError("HTTP is allowed only on loopback; use HTTPS")

        return value

    @property
    def username(self) -> str:
        return self.owner if isinstance(self.owner, str) else self.owner.username

    @property
    def server_url(self) -> str:
        return str(self.server).rstrip("/")


class Declarations(RootModel[dict[str, dict[str, Declaration]]]):
    def select(self, host: str, client: str) -> Declaration:
        if host not in self.root:
            raise ProvisionError(f"No Vikunja declarations for host {host}")

        if client not in self.root[host]:
            raise ProvisionError(f"No Vikunja declaration {host}/{client}")

        return self.root[host][client]


class Project(BaseModel):
    id: int
    title: str
    parent_project_id: int


class Account(BaseModel):
    id: PositiveInt
    username: str


class Bot(Account):
    name: str
    status: int


class Share(BaseModel):
    username: str
    permission: int


class Token(BaseModel):
    id: PositiveInt
    title: str
    owner_id: PositiveInt
    permissions: dict[str, list[str]]
    expires_at: AwareDatetime

    def matches(self, desired: TokenSpec) -> bool:
        permissions = {group: set(actions) for group, actions in self.permissions.items()}
        wanted = {group: set(actions) for group, actions in desired.permissions.items()}
        return (
            self.title == desired.title
            and permissions == wanted
            and self.expires_at == desired.expires_at
        )


class IssuedToken(Token):
    token: SecretStr = Field(min_length=4)


class Credentials(DeclarationModel):
    server: str
    # Existing encrypted bot records use bot_id until their next rotation.
    owner_id: PositiveInt = Field(validation_alias=AliasChoices("owner_id", "bot_id"))
    token_id: PositiveInt
    token: SecretStr = Field(min_length=4)
    previous_token_id: PositiveInt | None = None


class Report(BaseModel):
    changes: list[str]
