import json

import httpx
import pytest
from watchstate_tools.reconcile import Config, reconcile

config = Config(
    watchstate="http://watchstate/",
    jellyfin="http://jellyfin/",
    backendUrl="https://media.example",
    settings={"import": {"enabled": True}},
)


class MediaServices(httpx.BaseTransport):
    def __init__(self):
        self.backends = {}
        self.writes = 0

    def handle_request(self, request):
        path = request.url.path
        if path == "/System/Info":
            return httpx.Response(200, json={"Id": "local"})
        if path == "/Users":
            return httpx.Response(200, json=[{"Name": "viewer", "Id": "123"}])
        if path == "/backends/spec":
            return httpx.Response(200, json=[{"key": "import.enabled", "type": "bool"}])
        if path == "/backends":
            if request.method == "POST":
                self.writes += 1
                backend = json.loads(request.content)
                self.backends[backend["name"]] = backend
                return httpx.Response(201)
            return httpx.Response(200, json=list(self.backends.values()))
        backend = self.backends[path.removeprefix("/backend/")]
        if request.method == "PATCH":
            self.writes += 1
            for update in json.loads(request.content):
                target = backend
                *parents, key = update["key"].split(".")
                for parent in parents:
                    target = target.setdefault(parent, {})
                target[key] = update["value"]
        return httpx.Response(200, json=backend)

    def apply(self, accounts, settings=config):
        with (
            httpx.Client(transport=self, base_url=config.watchstate) as client,
            httpx.Client(transport=self, base_url=config.jellyfin) as jellyfin,
        ):
            return reconcile(client, jellyfin, settings, accounts, "dedicated")


def test_updates_only_managed_fields_and_stops_writing():
    services = MediaServices()
    accounts = {"source": "viewer"}
    assert services.apply(accounts) == 1
    backend = services.backends["source"]
    backend["import"] = {"lastSync": 123, "enabled": False}
    backend["token"] = "stale"
    assert services.apply(accounts) == 1
    assert backend["import"] == {"lastSync": 123, "enabled": True}
    assert backend["token"] == "dedicated"
    assert services.apply(accounts) == 0
    assert services.writes == 2


@pytest.mark.parametrize("field", ["user", "uuid", "type"])
def test_identity_conflict_blocks_all_writes(field):
    services = MediaServices()
    services.apply({"source": "viewer"})
    services.backends["source"][field] = "different"
    with pytest.raises(ValueError):
        services.apply({"new": "viewer", "source": "viewer"})
    assert services.writes == 1


@pytest.mark.parametrize(
    "settings",
    [
        {"import": {"lastSync": 0}},
        {"import": {"enabled": "false"}},
        {"options": {"unknown": True}},
        {"options.client": {"timeout": 1}},
    ],
)
def test_rejects_runtime_fields_and_settings_outside_the_live_schema(settings):
    services = MediaServices()
    with pytest.raises(ValueError):
        services.apply({"source": "viewer"}, config.model_copy(update={"settings": settings}))
    assert not services.writes
