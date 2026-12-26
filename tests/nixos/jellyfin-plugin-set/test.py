# ruff: noqa: F821
# The NixOS driver and shared Jellyfin API helper supply globals.


def assert_plugins_active():
    plugins = {plugin["Id"].replace("-", ""): plugin for plugin in api("Plugins")}
    for plugin_id, version in EXPECTED.items():
        assert plugin_id in plugins, plugins
        plugin = plugins[plugin_id]
        assert plugin["Version"] == version, plugin
        assert plugin["Status"] == "Active", plugin


def schedules():
    return {task["Key"]: task["Triggers"] for task in api("ScheduledTasks")}


machine.start()
machine.wait_for_unit("jellyfin.service")
machine.wait_for_unit("nginx.service")
machine.wait_for_open_port(8181)
machine.wait_for_unit("meilisearch.service")
token = ""

with subtest("a fresh server installs every external plugin from our catalogue"):
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
    api("Startup/FirstUser")
    api("Startup/Complete", method="POST")
    token = api("Users/AuthenticateByName", method="POST", data={"Username": "jellyfin"})[
        "AccessToken"
    ]
    machine.succeed("printf '%s\\n' " + shlex.quote(token) + " > /run/jellyfin-key")
    original = schedules()
    machine.succeed("systemctl start apinix-jellyfin.service")
    assert_plugins_active()
    packages = api("Packages")
    assert {package["guid"].replace("-", "") for package in packages} == set(EXPECTED), packages
    assert all(
        version["sourceUrl"].startswith("http://127.0.0.1:8181/")
        for package in packages
        for version in package["versions"]
    ), packages

with subtest("the first apply schedules Language Tags at 03:07 and preserves existing triggers"):
    applied = schedules()
    assert applied["LanguageTagsSetsRefreshLibraryTask"] == [
        {"Type": "DailyTrigger", "TimeOfDayTicks": 112_200_000_000}
    ]
    for key, triggers in original.items():
        assert applied[key] == triggers, key

with subtest("a second apply leaves plugins and schedules unchanged"):
    machine.succeed("systemctl start apinix-jellyfin.service")
    assert_plugins_active()
    assert schedules() == applied
    assert machine.succeed("apinix-jellyfin-preview").strip() == "No changes"
