from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from config_reconcile.readiness import ready_get
from pydantic import BaseModel, Field

from .api import AudiobookshelfError


class Account(BaseModel):
    id: str
    access_token: str | None = Field(default=None, alias="accessToken")


class ApiKey(BaseModel):
    name: str


class NewKey(BaseModel):
    token: str = Field(alias="apiKey", min_length=1)


def provision_key(
    client: httpx.Client,
    *,
    key_file: Path,
    password: str,
    timeout: float,
) -> None:
    """Use the existing bearer once, or initialize a new server and log in locally."""
    bootstrap_auth = client.headers.pop("Authorization", None)
    try:
        initialized = ready_get(client, "/status", timeout=timeout).json()["isInit"]
        if not isinstance(initialized, bool):
            raise AudiobookshelfError("Invalid Audiobookshelf initialization status")

        if initialized and key_file.exists():
            token = key_file.read_text().strip()
        else:
            if initialized and bootstrap_auth:
                client.headers["Authorization"] = bootstrap_auth
            user_id = bootstrap_account(client, initialized, password)
            token = create_key(client, user_id)
            # The server discloses the generated token only once.
            with NamedTemporaryFile(mode="w", dir=key_file.parent, delete=False) as output:
                output.write(token)
            Path(output.name).replace(key_file)
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
        raise AudiobookshelfError("Could not bootstrap the Audiobookshelf API key") from None

    client.headers["Authorization"] = f"Bearer {token}"


def bootstrap_account(client: httpx.Client, initialized: bool, password: str) -> str:
    if initialized:
        response = client.post("/api/authorize")
        if response.status_code != 401:
            return Account.model_validate(response.raise_for_status().json()["user"]).id

    # A run interrupted after /init can resume with the generated root password.
    if not password:
        raise AudiobookshelfError("Refusing to initialize without a root password")
    root = {"username": "root", "password": password}
    if not initialized:
        client.post("/init", json={"newRoot": root}).raise_for_status()

    response = client.post("/login", json=root).raise_for_status()
    user = Account.model_validate(response.json()["user"])
    if not user.access_token:
        raise AudiobookshelfError("Audiobookshelf login returned no access token")
    client.headers["Authorization"] = f"Bearer {user.access_token}"
    return user.id


def create_key(client: httpx.Client, user_id: str) -> str:
    name = "audiobookshelf-reconcile"
    keys = client.get("/api/api-keys").raise_for_status().json()["apiKeys"]
    if any(ApiKey.model_validate(key).name == name for key in keys):
        raise AudiobookshelfError("Restore the missing Audiobookshelf reconciliation key")

    payload = {"name": name, "userId": user_id, "isActive": True}
    response = client.post("/api/api-keys", json=payload).raise_for_status()
    return NewKey.model_validate(response.json()["apiKey"]).token
