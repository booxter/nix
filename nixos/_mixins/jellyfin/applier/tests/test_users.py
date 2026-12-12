from pathlib import Path

import pytest
from config_reconcile import Object
from jellyfin_config.users import User, reconcile_users
from pydantic import JsonValue


class Server:
    def __init__(self) -> None:
        self.users: list[JsonValue] = []
        self.folder: Object = {
            "Name": "Family",
            "ItemId": "abc",
            "CollectionType": "movies",
            "LibraryOptions": {},
        }
        self.libraries: list[JsonValue] = [self.folder]

    def get(self, path: str) -> JsonValue:
        return self.users if path == "/Users" else self.libraries

    def post(self, path: str, body: Object) -> JsonValue:
        if path == "/Users/New":
            assert body["Password"] == "initial"
            account: Object = {"Name": body["Name"], "Id": "123", "Policy": {}, "Configuration": {}}
            self.users.append(account)
            return account

        user = self.users[0]
        assert isinstance(user, dict)
        key = "Policy" if path.endswith("/Policy") else "Configuration"
        user[key] = body
        return None


def test_user_access(tmp_path: Path) -> None:
    api = Server()
    password = tmp_path / "password"
    user = User(
        passwordFile=password,
        policy={"EnabledFolders": ["Family"]},
        configuration={"OrderedViews": ["Family"]},
    )
    users = {"guest": user}
    assert reconcile_users(api, users, check=True) == ["guest"]
    assert not api.users
    password.write_text("initial\n")
    reconcile_users(api, users, check=False)
    assert api.users == [
        {
            "Name": "guest",
            "Id": "123",
            "Policy": {"EnabledFolders": ["abc"]},
            "Configuration": {"OrderedViews": ["abc"]},
        }
    ]
    password.unlink()
    assert reconcile_users(api, users, check=False) == []


def test_invalid_access_blocks_creation() -> None:
    api = Server()
    user = User(
        passwordFile=Path("unused"), policy={"EnabledFolders": ["Missing"]}, configuration={}
    )
    with pytest.raises(ValueError, match="Unknown library"):
        reconcile_users(api, {"guest": user}, check=False)
    api.libraries.append(api.folder)
    with pytest.raises(ValueError, match="Ambiguous"):
        reconcile_users(api, {"guest": user}, check=False)
    assert api.users == []
