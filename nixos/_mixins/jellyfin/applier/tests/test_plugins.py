from uuid import uuid4

import httpx
import pytest
from config_reconcile import Object
from jellyfin_config.plugins import Plugin, reconcile_plugins
from pydantic import JsonValue


class Server:
    def __init__(self, plugin: Plugin) -> None:
        self.plugin = plugin
        self.installed = False
        self.status = 404
        self.settings: Object = {"Other": True}

    def get(self, path: str) -> JsonValue:
        if path == "/Plugins":
            return [{"Id": self.plugin.id.hex}] if self.installed else []
        httpx.Response(self.status, request=httpx.Request("GET", path)).raise_for_status()
        return self.settings

    def post(self, path: str, body: Object) -> JsonValue:
        if path.startswith("/Packages/"):
            self.installed = True
        else:
            self.settings = body
        return None


def test_plugin_lifecycle() -> None:
    plugin = Plugin(id=uuid4(), name="Webhook", configuration={"Targets": [{"Active": True}]})
    api = Server(plugin)
    assert reconcile_plugins(api, [plugin], check=True)
    assert not api.installed
    reconcile_plugins(api, [plugin], check=False)
    assert api.installed
    assert reconcile_plugins(api, [plugin], check=False)
    api.status = 403
    with pytest.raises(httpx.HTTPStatusError):
        reconcile_plugins(api, [plugin], check=False)
    api.status = 200
    reconcile_plugins(api, [plugin], check=False)
    assert api.settings == {"Other": True, "Targets": [{"Active": True}]}
    api.settings["Targets"] = [{"Active": True, "Default": 3}]
    assert reconcile_plugins(api, [plugin], check=True) == []
