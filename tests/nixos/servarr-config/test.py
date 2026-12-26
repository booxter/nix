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


def check_family(base, profiles):
    (shorts,) = request(base + "/importlist")
    assert shorts["qualityProfileId"] == profiles["Family HD or Worse"]["id"]
    assert shorts["rootFolderPath"] == "/srv/family"
    tags = {tag["id"]: tag["label"] for tag in request(base + "/tag")}
    assert [tags[tag] for tag in shorts["tags"]] == ["shorts"]
    for suffix in ("HD", "HD or Worse"):
        regular = profiles[f"Default {suffix}"]
        family = profiles[f"Family {suffix}"]
        assert family["items"] == regular["items"]
        assert family["cutoffFormatScore"] == 50
        scores = {item["name"]: item["score"] for item in family["formatItems"]}
        assert scores["Prefer with Russian"] == 0
        assert scores["Original English with voice-over markers"] == 0
        assert scores["Prefer with English"] == 50

    request(
        base + "/movie",
        {
            "title": "Reflink Movie",
            "tmdbId": 1,
            "qualityProfileId": profiles["Default HD or Worse"]["id"],
            "rootFolderPath": "/srv/family",
            "monitored": True,
            "minimumAvailability": "released",
            "addOptions": {"searchForMovie": False},
        },
    )
    assert machine.execute("radarr-movie-profiles-preview")[0] == 2
    machine.succeed("systemctl start apinix-radarr")
    (movie,) = request(base + "/movie")
    assert movie["qualityProfileId"] == profiles["Family HD or Worse"]["id"]
    assert movie["monitored"]
    movie["path"] = "/srv/movies/Reflink Movie"
    request(base + "/movie", movie)
    machine.succeed("systemctl start apinix-radarr")
    (moved,) = request(base + "/movie")
    assert moved["qualityProfileId"] == profiles["Default HD or Worse"]["id"]
    machine.succeed("radarr-movie-profiles-preview")
    assert machine.succeed("apinix-radarr-preview").strip() == "No changes"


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


def seed_indexer(base):
    schemas = request(base + "/indexer/schema")
    indexer = next(row for row in schemas if row["implementation"] == "Torznab")
    indexer.pop("id", None)
    # Disabled providers can be updated without contacting a real tracker.
    indexer.update(name="Private fixture", enable=False, priority=25, appProfileId=1)
    request(base + "/indexer", indexer)


def configure_indexer(key):
    collection = {
        "Private fixture": {
            "implementation": "Torznab",
            "priority": 15,
            "fields": {"baseUrl": "https://fixture.invalid", "apiKey": key},
        }
    }
    machine.succeed(
        f"umask 077; printf %s {shlex.quote(json.dumps(collection))} > /run/private-indexers"
    )
    preview = machine.succeed("apinix-prowlarr-preview")
    assert "indexer" in preview
    assert "Private fixture" not in preview
    assert key not in preview


def check_indexer(base):
    (indexer,) = request(base + "/indexer")
    assert indexer["enable"] is False
    assert indexer["priority"] == 15
    assert (
        next(f["value"] for f in indexer["fields"] if f["name"] == "baseUrl")
        == "https://fixture.invalid"
    )
    log = machine.succeed(
        "journalctl -u apinix-prowlarr --no-pager; cat /var/lib/apinix-prowlarr/credentials.json"
    )
    assert "Private fixture" not in log
    assert "fixture-token" not in log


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
            if name == "sonarr":
                seed_client(base)
        else:
            seed_indexer(base)
            configure_indexer("initial-fixture-token")
        assert "Would" in machine.succeed(f"apinix-{name}-preview")
        assert not request(base + "/tag")
        machine.succeed(f"systemctl start apinix-{name}")
        assert "managed" in [tag["label"] for tag in request(base + "/tag")]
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
            check_indexer(base)
            assert machine.succeed("apinix-prowlarr-preview").strip() == "No changes"
            configure_indexer("rotated-fixture-token")
            machine.succeed("systemctl start apinix-prowlarr")
            check_indexer(base)
        if name == "sonarr":
            naming = request(base + "/config/naming")
            assert naming["colonReplacementFormat"] == 4
            assert naming["multiEpisodeStyle"] == 5
        if name == "lidarr":
            assert request(base + "/config/metadataprovider")["writeAudioTags"] == "sync"
        assert machine.succeed(f"apinix-{name}-preview").strip() == "No changes"
        if name in ("radarr", "sonarr"):
            profiles = {p["name"]: p for p in request(base + "/qualityprofile")}
            if name == "radarr":
                check_family(base, profiles)
            hd = profiles["Default HD"]
            assert hd["cutoff"] == (30 if name == "radarr" else 20)
            assert any(f["score"] == 17 for f in hd["formatItems"])
            hd["cutoffFormatScore"] = 1
            request(base + "/qualityprofile", hd)
            machine.succeed(f"systemctl start apinix-{name}")
            repaired = request(base + f"/qualityprofile/{hd['id']}")
            assert repaired["cutoffFormatScore"] == (67 if name == "radarr" else 0)
