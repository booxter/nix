# ruff: noqa: F821
# The test driver supplies machine and subtest.
import json
import shlex


def request(url, body=None):
    command = ["curl", "-fsS", "-H", "X-Api-Key: servarr-config-test-key"]
    if body is not None:
        if "id" in body:
            command.extend(["-X", "PUT"])
            url += "/" + str(body["id"])
        command.extend(["--json", json.dumps(body)])
    result = machine.succeed(shlex.join([*command, url]))
    if body is None:
        return json.loads(result)
    return None


def seed_client(base):
    schemas = request(base + "/downloadclient/schema")
    client = next(row for row in schemas if row["implementation"] == "Transmission")
    client.pop("id", None)
    client.update(name="Local", enable=False, priority=2)
    for field in client["fields"]:
        if field["name"] == "host":
            field["value"] = "localhost"
        if field["name"] == "port":
            field["value"] = 9091
    request(base + "/downloadclient", client)


machine.start()
for name, port, version in [
    ("radarr", 7878, 3),
    ("sonarr", 8989, 3),
    ("lidarr", 8686, 1),
    ("prowlarr", 9696, 1),
]:
    with subtest(f"{name} adopts settings and preserves unmanaged fields"):
        base = f"http://127.0.0.1:{port}/api/v{version}"
        machine.wait_until_succeeds(f"curl -fsS -H 'X-Api-Key: servarr-config-test-key' {base}/tag")
        path = base + "/config/mediamanagement"
        if name != "prowlarr":
            current = request(path)
            current.update(copyUsingHardlinks=name == "lidarr", recycleBinCleanupDays=18)
            request(path, current)
            seed_client(base)
        assert machine.execute(f"{name}-config-preview")[0] == 2
        assert not request(base + "/tag")
        machine.succeed(f"systemctl start {name}-config")
        assert [tag["label"] for tag in request(base + "/tag")] == ["managed"]
        if name != "prowlarr":
            actual = request(path)
            assert actual["copyUsingHardlinks"] == (name != "lidarr")
            assert actual["recycleBinCleanupDays"] == 18
            (client,) = request(base + "/downloadclient")
            assert client["priority"] == 2
            assert next(f["value"] for f in client["fields"] if f["name"] == "port") == 9092
        else:
            (profile,) = request(base + "/appprofile")
            assert profile["enableRss"] is False
        if name == "lidarr":
            assert request(base + "/config/metadataprovider")["writeAudioTags"] == "sync"
        machine.succeed(f"{name}-config-preview")
        exported = json.loads(machine.succeed(f"{name}-config-export"))
        assert "managed" in exported["resources"]["tag"]
        assert "host" not in exported["settings"]
