from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from pydantic import BaseModel, Field

from .api import PinepodsApiError
from .generated import (
    CreateApiKeyRequest,
    CreateFirstAdminRequest,
    GetUserResponse,
    LoginResponse,
    UserDetails,
)


class NewKey(BaseModel):
    api_key: str = Field(min_length=1)


def usable_key(client: httpx.Client, key: str, username: str) -> bool:
    headers = {"Api-Key": key}
    response = client.get("/api/data/get_user", headers=headers)
    if response.status_code == 401:
        return False
    user = GetUserResponse.model_validate(response.raise_for_status().json())
    response = client.get(f"/api/data/user_details_id/{user.retrieved_id}", headers=headers)
    details = UserDetails.model_validate(response.raise_for_status().json())
    if details.Username != username.lower():
        raise PinepodsApiError("PinePods API key belongs to a different user")
    # Global settings require administrative access in addition to ownership.
    client.get("/api/data/ai_settings", headers=headers).raise_for_status()
    return True


def provision_key(client: httpx.Client, owner: CreateFirstAdminRequest) -> str:
    response = client.get("/api/data/get_key", auth=(owner.username, owner.password))
    login = LoginResponse.model_validate(response.raise_for_status().json())
    if not login.retrieved_key or login.user_id is None:
        raise PinepodsApiError("PinePods login did not return an API key")
    request = CreateApiKeyRequest(user_id=login.user_id, rssonly=False)
    response = client.post(
        "/api/data/create_api_key",
        headers={"Api-Key": login.retrieved_key},
        json=request.model_dump(exclude_none=True),
    )
    return NewKey.model_validate(response.raise_for_status().json()).api_key


def write_key(path: Path, key: str) -> None:
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        output.write(key)
    Path(output.name).replace(path)


def prepare_key(
    client: httpx.Client,
    owner: CreateFirstAdminRequest,
    configured: str,
    generated: Path,
    active: Path,
) -> None:
    # A new database cannot recognize the previous installation's SOPS key.
    # Persist only server-issued replacements. Publish the selected credential
    # in /run for systemd to pass to the unprivileged configuration services.
    try:
        key = configured
        if not key or not usable_key(client, key, owner.username):
            key = generated.read_text().strip() if generated.exists() else ""
            if not key or not usable_key(client, key, owner.username):
                key = provision_key(client, owner)
                write_key(generated, key)
                if not usable_key(client, key, owner.username):
                    raise PinepodsApiError("PinePods rejected its newly provisioned key")
        write_key(active, key)
    except (httpx.HTTPError, ValueError):
        raise PinepodsApiError("Failed to prepare PinePods API credentials") from None
