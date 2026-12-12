# ruff: noqa: F821
# The test driver supplies machine and subtest.
import json
import shlex


def request(url, body=None):
    command = ["curl", "-fsS", "-H", "X-Api-Key: servarr-config-test-key"]
    if body is not None:
        command.extend(["-X", "PUT", "--json", json.dumps(body)])
        url += "/" + str(body["id"])
    result = machine.succeed(shlex.join([*command, url]))
    if body is None:
        return json.loads(result)
    return None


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
        assert machine.execute(f"{name}-config-preview")[0] == 2
        assert not request(base + "/tag")
        machine.succeed(f"systemctl start {name}-config")
        assert [tag["label"] for tag in request(base + "/tag")] == ["managed"]
        if name != "prowlarr":
            actual = request(path)
            assert actual["copyUsingHardlinks"] == (name != "lidarr")
            assert actual["recycleBinCleanupDays"] == 18
        if name == "lidarr":
            assert request(base + "/config/metadataprovider")["writeAudioTags"] == "sync"
        machine.succeed(f"{name}-config-preview")
        exported = json.loads(machine.succeed(f"{name}-config-export"))
        assert "managed" in exported["resources"]["tag"]
        assert "host" not in exported["settings"]
