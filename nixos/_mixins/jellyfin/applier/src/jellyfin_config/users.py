from pathlib import Path

from config_reconcile import Object, difference, overlay
from pydantic import BaseModel, Field, JsonValue, TypeAdapter

from .api import Api
from .libraries import Folder, folders


class User(BaseModel):
    passwordFile: Path
    policy: Object
    configuration: Object


class Account(BaseModel):
    name: str = Field(alias="Name")
    id: str = Field(alias="Id")
    policy: Object = Field(alias="Policy")
    configuration: Object = Field(alias="Configuration")


def resolve(values: Object, key: str, libraries: dict[str, Folder]) -> Object:
    names = values.get(key)
    if not isinstance(names, list):
        return values

    ids: list[JsonValue] = []
    for name in names:
        if not isinstance(name, str) or name not in libraries:
            raise ValueError(f"Unknown library in {key}: {name}")
        ids.append(libraries[name].id)
    return {**values, key: ids}


def reconcile_users(api: Api, users: dict[str, User], *, check: bool) -> list[str]:
    if not users:
        return []

    # Resolve every restriction before creating accounts or granting access.
    libraries = folders(api)
    desired = {
        name: (
            resolve(user.policy, "EnabledFolders", libraries),
            resolve(user.configuration, "OrderedViews", libraries),
        )
        for name, user in users.items()
    }
    accounts = TypeAdapter(list[Account]).validate_python(api.get("/Users"))
    current = {account.name: account for account in accounts}
    pending = []
    for name, (policy, preferences) in desired.items():
        account = current.get(name)
        if account is None:
            pending.append(name)
            if check:
                continue
            account = Account.model_validate(
                api.post(
                    "/Users/New",
                    {
                        "Name": name,
                        "Password": users[name].passwordFile.read_text().rstrip("\n"),
                    },
                )
            )

        for path, live, wanted in [
            (f"/Users/{account.id}/Policy", account.policy, policy),
            (f"/Users/Configuration?userId={account.id}", account.configuration, preferences),
        ]:
            changes = difference(live, wanted)
            if changes:
                pending.append(path)
                if not check:
                    api.post(path, overlay(live, changes))

    if pending and not check and reconcile_users(api, users, check=True):
        raise ValueError("User settings differ after reconciliation")
    return pending
