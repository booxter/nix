# ruff: noqa: F821
# The NixOS test driver supplies machine, retry, and subtest.
def reconcile():
    machine.succeed("systemctl restart jellyfin-config.service")
    configuration = api("System/Configuration")
    assert configuration["ServerName"] == "catalogue-test", configuration
    repositories = configuration["PluginRepositories"]
    assert {repository["Name"] for repository in repositories} == {
        "Local builds",
        "Existing repository",
    }, repositories
    assert all(repository["Enabled"] for repository in repositories), repositories
    assert api("Packages") == []


machine.start()
machine.wait_for_unit("jellyfin.service")
machine.wait_for_unit("nginx.service")
token = ""

with subtest("catalogue serves JSON only on loopback"):
    machine.wait_for_open_port(8181)
    assert json.loads(machine.succeed("curl -fsS http://127.0.0.1:8181/manifest.json")) == []
    listeners = machine.succeed("ss -H -ltn 'sport = :8181'").splitlines()
    assert len(listeners) == 1 and "127.0.0.1:8181" in listeners[0], listeners
    machine.fail(
        "curl --noproxy '*' -fsS --connect-timeout 2 http://192.168.1.1:8181/manifest.json"
    )

with subtest("Jellyfin registers the empty catalogue alongside existing repositories"):
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
    api("Startup/FirstUser")
    api("Startup/Complete", method="POST")
    session = api("Users/AuthenticateByName", method="POST", data={"Username": "jellyfin"})
    token = session["AccessToken"]
    machine.succeed("printf '%s\\n' " + shlex.quote(token) + " > /run/jellyfin-key")
    machine.succeed("echo first-password > /run/viewer-password")
    machine.fail("jellyfin-config-preview")
    assert api("System/Configuration")["ServerName"] != "catalogue-test"
    reconcile()
    assert api("System/Configuration/encoding")["EncodingThreadCount"] == 3
    assert api("System/Configuration/network")["KnownProxies"] == ["127.0.0.1"]
    assert not api("System/Configuration/metadata")["UseFileCreationTimeForDateAdded"]
    machine.succeed("jellyfin-config-preview")

with subtest("user access is restricted to the named library and passwords are creation-only"):
    viewer = next(user for user in api("Users") if user["Name"] == "viewer")
    library_id = api("Library/VirtualFolders")[0]["ItemId"]
    assert not viewer["Policy"]["EnableAllFolders"]
    assert viewer["Policy"]["EnabledFolders"] == [library_id]
    assert viewer["Configuration"]["OrderedViews"] == [library_id]
    assert viewer["Configuration"]["SubtitleMode"] == "Smart"
    machine.succeed("echo changed > /run/viewer-password")
    reconcile()
    api(
        "Users/AuthenticateByName",
        method="POST",
        data={"Username": "viewer", "Pw": "first-password"},
    )

with subtest("library options converge without losing unmanaged fields"):
    (folder,) = api("Library/VirtualFolders")
    assert folder["Name"] == "Фильмы"
    assert folder["Locations"] == ["/srv/movies"]
    options = folder["LibraryOptions"]
    options.update(EnableRealtimeMonitor=True, AutomaticRefreshIntervalDays=18)
    api(
        "Library/VirtualFolders/LibraryOptions",
        method="POST",
        data={"Id": folder["ItemId"], "LibraryOptions": options},
    )
    reconcile()
    options = api("Library/VirtualFolders")[0]["LibraryOptions"]
    assert not options["EnableRealtimeMonitor"]
    assert options["AutomaticRefreshIntervalDays"] == 18
    machine.succeed("jellyfin-config-preview")

with subtest("one reconciliation replaces a larger existing repository list"):
    configuration = api("System/Configuration")
    configuration["EnableMetrics"] = True
    configuration["PluginRepositories"] = [
        {
            "Name": f"Old repository {index}",
            "Url": f"http://127.0.0.1:8181/existing.json?old={index}",
            "Enabled": True,
        }
        for index in range(6)
    ]
    api("System/Configuration", method="POST", data=configuration)
    reconcile()
    assert api("System/Configuration")["EnableMetrics"] is True
    reconcile()

with subtest("registration survives restarting Jellyfin and nginx"):
    machine.succeed("systemctl restart nginx.service jellyfin.service")
    machine.wait_until_succeeds(
        shlex.join(
            [
                "curl",
                "-fsS",
                "-H",
                f'Authorization: MediaBrowser Token="{token}"',
                "http://127.0.0.1:8096/Plugins",
            ]
        )
    )
    reconcile()
