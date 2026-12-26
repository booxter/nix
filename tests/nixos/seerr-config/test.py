# ruff: noqa: F821
# The NixOS test driver supplies machine, start_all, and subtest.

import json
import shlex


def request(path, values=None, *, method="POST", authenticated=True):
    command = ["curl", "--fail-with-body", "--silent", "--show-error"]
    if authenticated:
        command.extend(["-H", f"X-Api-Key: {api_key}"])

    if values is not None:
        command.extend(
            ["-X", method, "-H", "Content-Type: application/json", "-d", json.dumps(values)]
        )

    command.append(f"http://127.0.0.1:5055/api/v1/{path}")
    return json.loads(machine.succeed(shlex.join(command)))


def settings(resource, values=None, *, method="POST"):
    return request(f"settings/{resource}", values, method=method)


def mutations():
    return json.loads(machine.succeed("curl --fail -sS http://127.0.0.1:5056/__requests"))


def reconcile():
    status, output = machine.execute("systemctl start apinix-seerr.service")
    if status:
        journal = machine.succeed(
            "journalctl --no-pager -u apinix-seerr.service -u seerr.service "
            "-u fixture-proxy.service -u fixture-jellyfin.service -u fixture-tvdb.service"
        )
        raise RuntimeError(f"Reconciliation failed:\n{output}\n{journal}")

    machine.wait_until_succeeds("curl --fail -sS http://127.0.0.1:5055/api/v1/status")


def arr_instance(name, profile):
    return {
        "name": name,
        "hostname": "127.0.0.1",
        "port": 9,
        "apiKey": "fixture-arr-key",
        "useSsl": False,
        "baseUrl": "",
        "activeProfileId": profile,
        "activeProfileName": "Existing profile",
        "activeDirectory": "/media",
        "is4k": False,
        "isDefault": False,
        "minimumAvailability": "released",
        "tags": [42],
        "enableSeasonFolders": True,
        "monitorNewItems": "all",
    }


start_all()
machine.wait_for_unit("nginx.service")
machine.wait_for_unit("seerr.service")
machine.wait_for_unit("fixture-jellyfin.service")
machine.wait_for_unit("fixture-proxy.service")
machine.wait_for_unit("fixture-tvdb.service")
machine.succeed("systemctl stop apinix-seerr.timer")
machine.wait_for_open_port(5055)
machine.wait_until_succeeds("curl --fail -sS http://127.0.0.1:5055/api/v1/status")
api_key = "fixture-seerr-key"

with subtest("the first administrator is created through Jellyfin sign-in"):
    admin = request(
        "auth/jellyfin",
        {
            "username": "admin",
            "password": "test-password",
            "hostname": "127.0.0.1",
            "port": 8096,
            "urlBase": "",
            "useSsl": False,
            "serverType": 2,
            "email": "admin@example.test",
        },
        authenticated=False,
    )
    assert admin["id"] == 1
    assert settings("main")["apiKey"] == api_key
    libraries = settings("jellyfin/library/sync", {})
    assert {library["id"] for library in libraries} == {"movies", "television"}

    for resource in ("sonarr", "radarr"):
        existing = arr_instance("Movies" if resource == "radarr" else "Shows", 1)
        existing["port"] = 7878 if resource == "radarr" else 8989
        assert settings(resource, existing)["id"] == 0
        assert settings(resource, arr_instance("Unmanaged instance", 2))["id"] == 1

    settings("network", {"proxy": {"hostname": "ui-proxy.example.test", "port": 3128}})
    machine.succeed("systemctl start apinix-radarr apinix-sonarr")
    machine.succeed("touch /run/seerr-test-ready")

with subtest("preview detects drift without mutating the real API"):
    before = mutations()
    status, output = machine.execute("apinix-seerr-preview")
    assert status == 0 and "Would update" in output, output
    assert mutations() == before
    assert "initial-telegram-token" not in output
    assert "managed-jellyfin-key" not in output
    assert "12345" not in output
    assert api_key not in output

with subtest("the oneshot reconciles each supported resource through HTTP"):
    reconcile()
    main = settings("main")
    assert main["applicationTitle"] == "Declarative requests"
    assert main["defaultPermissions"] == 8352
    network = settings("network")
    assert network["forceIpv4First"] is True
    assert network["apiRequestTimeout"] == 17000
    assert network["proxy"]["user"] == "managed-proxy-user"
    assert network["proxy"]["hostname"] == "ui-proxy.example.test"
    assert network["proxy"]["port"] == 3128

    for resource, name, port in (
        ("sonarr", "Shows", 8989),
        ("radarr", "Movies", 7878),
    ):
        profiles = json.loads(
            machine.succeed(
                f"curl -fsS -H 'X-Api-Key: fixture-arr-key' http://127.0.0.1:{port}/api/v3/qualityprofile"
            )
        )
        ids = {p["name"]: p["id"] for p in profiles}
        instances = settings(resource)
        assert instances[0]["id"] == 0
        assert instances[0]["name"] == name
        assert instances[0]["activeProfileId"] == ids["Default HD"]
        assert instances[0]["tags"] == ([] if resource == "sonarr" else [42])
        assert instances[0]["activeDirectory"] == "/media"
        assert instances[1]["name"] == "Unmanaged instance"
        if resource == "radarr":
            assert len(instances) == 3
            family_id = next(row["id"] for row in instances if row["name"] == "Family")
            family = request(f"service/radarr/{family_id}")["server"]
            assert family["activeProfileId"] == ids["Family HD"]
            assert family["activeDirectory"] == "/family"
            assert family["isDefault"] is False

    telegram = settings("notifications/telegram")
    assert telegram["enabled"] is True
    assert telegram["types"] == 2
    assert telegram["options"]["botAPI"] == "initial-telegram-token"
    assert telegram["options"]["chatId"] == "12345"
    assert settings("jellyfin")["externalHostname"] == "https://watch.example.test"
    assert settings("jellyfin")["apiKey"] == "managed-jellyfin-key"
    libraries = {library["id"]: library for library in settings("jellyfin/library")}
    assert libraries["movies"]["enabled"] is True
    assert libraries["television"]["enabled"] is False
    jobs = {job["id"]: job for job in settings("jobs")}
    assert jobs["jellyfin-full-scan"]["cronSchedule"] == "0 17 3 * * *"
    assert settings("metadatas") == {"tv": "tvdb", "anime": "tvdb"}

with subtest("a converged preview and apply issue no mutating requests"):
    before = mutations()
    assert machine.succeed("apinix-seerr-preview").strip() == "No changes"
    reconcile()
    assert mutations() == before

with subtest("Seerr selects the folder and profile before Radarr searches"):
    for tmdb, server, folder, profile in (
        (1, "Family", "/family", "Family HD"),
        (2, "Movies", "/media", "Default HD"),
    ):
        integration = next(row for row in settings("radarr") if row["name"] == server)
        choices = request(f"service/radarr/{integration['id']}")["profiles"]
        expected = next(row["id"] for row in choices if row["name"] == profile)
        request(
            "request",
            {
                "mediaType": "movie",
                "mediaId": tmdb,
                "is4k": False,
                "serverId": integration["id"],
            },
        )
        query = f"curl -fsS -H 'X-Api-Key: fixture-arr-key' http://127.0.0.1:7878/api/v3/movie?tmdbId={tmdb}"
        machine.wait_until_succeeds(f"{query} | grep qualityProfileId", timeout=45)
        (movie,) = json.loads(machine.succeed(query))
        assert movie["path"].startswith(folder + "/")
        assert movie["qualityProfileId"] == expected

with subtest("an adopted configuration repairs only the field that drifted"):
    settings("main", {"applicationTitle": "A changed title"})
    before = mutations()
    reconcile()
    assert mutations()[len(before) :] == [{"method": "POST", "path": "/api/v1/settings/main"}]
    assert settings("main")["applicationTitle"] == "Declarative requests"

with subtest("omitted nested settings remain unmanaged without causing writes"):
    settings("network", {"proxy": {"hostname": "changed-through-ui.example.test"}})
    before = mutations()
    assert machine.succeed("apinix-seerr-preview").strip() == "No changes"
    reconcile()
    assert mutations() == before
    assert settings("network")["proxy"]["hostname"] == "changed-through-ui.example.test"

with subtest("the timer repairs drift and reads rotated runtime credentials"):
    settings("main", {"applicationTitle": "UI title"})
    settings("network", {"proxy": {"user": "UI proxy user"}})
    settings("jellyfin/library/movies", {"enabled": False}, method="PUT")
    settings("jobs/jellyfin-full-scan/schedule", {"schedule": "0 23 3 * * *"})
    machine.succeed("printf %s rotated-telegram-token > /run/telegram-token")
    machine.succeed("printf %s rotated-jellyfin-key > /run/jellyfin-key")
    before = mutations()
    status, output = machine.execute("apinix-seerr-preview")
    assert status == 0 and "Would update" in output, output
    assert mutations() == before
    assert "rotated-telegram-token" not in output
    assert "rotated-jellyfin-key" not in output

    machine.succeed("systemctl start apinix-seerr.timer")
    machine.wait_until_succeeds("apinix-seerr-preview | grep -Fx 'No changes'")
    machine.succeed("systemctl stop apinix-seerr.timer")
    reconcile()
    assert settings("main")["applicationTitle"] == "Declarative requests"
    assert settings("network")["proxy"]["user"] == "managed-proxy-user"
    assert settings("network")["proxy"]["hostname"] == "changed-through-ui.example.test"
    assert settings("notifications/telegram")["options"]["botAPI"] == "rotated-telegram-token"
    assert settings("jellyfin")["apiKey"] == "rotated-jellyfin-key"
    assert (
        next(library for library in settings("jellyfin/library") if library["id"] == "movies")[
            "enabled"
        ]
        is True
    )
    assert (
        next(job for job in settings("jobs") if job["id"] == "jellyfin-full-scan")["cronSchedule"]
        == "0 17 3 * * *"
    )
    assert len(mutations()) > len(before)

with subtest("API changes survive a Seerr restart and remain converged"):
    machine.succeed("systemctl restart seerr.service")
    machine.wait_until_succeeds("curl --fail -sS http://127.0.0.1:5055/api/v1/status")
    before = mutations()
    assert machine.succeed("apinix-seerr-preview").strip() == "No changes"
    reconcile()
    assert mutations() == before
    assert settings("main")["apiKey"] == api_key
    assert settings("notifications/telegram")["options"]["botAPI"] == "rotated-telegram-token"

with subtest("A rotated key overrides the saved key on an existing server"):
    api_key = "rotated-seerr-key"
    machine.succeed(
        f"echo API_KEY={api_key} > /run/seerr.env",
        "systemctl restart seerr.service",
    )
    machine.wait_until_succeeds("curl --fail -sS http://127.0.0.1:5055/api/v1/status")
    assert settings("main")["apiKey"] == api_key
    machine.fail("apinix-seerr-preview")
    machine.succeed(f"echo {api_key} > /run/seerr-key")
    assert machine.succeed("apinix-seerr-preview").strip() == "No changes"
    reconcile()
