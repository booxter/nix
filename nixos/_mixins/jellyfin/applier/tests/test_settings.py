import pytest
from config_reconcile import Object
from jellyfin_config.cli import Manifest, reconcile
from pydantic import JsonValue


class Server:
    def __init__(self, *, writable: bool = True) -> None:
        self.live: Object = {"Nested": {"other": 42}, "Names": ["x"]}
        self.writable = writable
        self.writes = 0

    def get(self, path: str) -> JsonValue:
        return self.live

    def post(self, path: str, body: Object) -> JsonValue:
        self.writes += 1
        if self.writable:
            self.live = body
        return None


def test_preview_apply_and_drift() -> None:
    api = Server()
    config = Manifest(settings={"/system": {"Nested": {"Flag": False}, "Names": []}})
    assert reconcile(api, config, check=True) == ["/system"]
    assert api.writes == 0
    assert reconcile(api, config, check=False) == ["/system"]
    assert api.live == {"Nested": {"Flag": False, "other": 42}, "Names": []}
    assert reconcile(api, config, check=False) == []
    assert api.writes == 1
    api.live["Names"] = ["drift"]
    assert reconcile(api, config, check=False) == ["/system"]


def test_ignored_update() -> None:
    with pytest.raises(ValueError, match="Read-back"):
        reconcile(Server(writable=False), Manifest(settings={"/system": {"A": 2}}), check=False)
