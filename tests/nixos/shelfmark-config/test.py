# ruff: noqa: F821
# The NixOS test driver supplies machine, start_all, and subtest.

import json
import shlex

start_all()
machine.wait_for_unit("shelfmark.service")
machine.wait_for_unit("shelfmark-config.timer")


def request(tab, values=None, action=None):
    command = [
        "curl",
        "--silent",
        "--show-error",
        "-H",
        "X-Api-Key: test-api-key",
    ]
    if action is None:
        command.append("--fail")
    if values is not None:
        command.extend(
            [
                "-X",
                "POST" if action else "PUT",
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps(values),
            ]
        )
    path = f"/api/settings/{tab}"
    if action:
        path += f"/action/{action}"
    command.append(f"http://127.0.0.1:8084{path}")
    return json.loads(machine.succeed(shlex.join(command)))


def settings(tab):
    return {field["key"]: field for field in request(tab)["fields"] if "value" in field}


with subtest("the oneshot applies settings through the authenticated API"):
    machine.succeed("systemctl start shelfmark-config.service")
    machine.wait_for_open_port(8084)
    assert settings("general")["SEARCH_PAGE_TITLE"]["value"] == "Declarative library"
    assert settings("downloads")["MAX_CONCURRENT_DOWNLOADS"]["value"] == 7
    assert settings("downloads")["HARDLINK_TORRENTS"]["value"] is False
    assert settings("search_mode")["BOOK_LANGUAGE"]["value"] == ["en", "ru"]
    advanced = settings("advanced")
    assert advanced["COVERS_CACHE_TTL"]["value"] == 0
    assert advanced["MAIN_LOOP_SLEEP_TIME"]["value"] == 9
    assert advanced["PROWLARR_REMOTE_PATH_MAPPINGS"]["value"] == [
        {"host": "transmission", "remotePath": "/downloads", "localPath": "/library"}
    ]
    assert not advanced["PROWLARR_REMOTE_PATH_MAPPINGS"]["fromEnv"]
    assert settings("prowlarr_config")["PROWLARR_API_KEY"]["value"] == ""
    machine.succeed(
        "jq -e '.PROWLARR_API_KEY == \"test-prowlarr-key\"' "
        "/var/lib/shelfmark/plugins/prowlarr_config.json"
    )
    machine.succeed("test ! -e /var/lib/shelfmark-config/restart-required")

with subtest("the timer repairs drift and leaves unmanaged settings alone"):
    request(
        "general",
        {
            "SEARCH_PAGE_TITLE": "Changed through the UI",
            "CALIBRE_WEB_URL": "https://library.example",
        },
    )
    machine.succeed("printf %s rotated-prowlarr-key > /run/prowlarr-api-key")
    machine.wait_until_succeeds(
        "curl --fail -sS -H 'X-Api-Key: test-api-key' http://127.0.0.1:8084/api/settings/general "
        "| grep -F 'Declarative library'"
    )
    machine.wait_until_succeeds(
        "jq -e '.PROWLARR_API_KEY == \"rotated-prowlarr-key\"' "
        "/var/lib/shelfmark/plugins/prowlarr_config.json"
    )
    assert settings("general")["CALIBRE_WEB_URL"]["value"] == "https://library.example"
    assert settings("prowlarr_config")["PROWLARR_API_KEY"]["value"] == ""

with subtest("test actions do not send stored credentials to a changed address"):
    result = request(
        "prowlarr_config", {"PROWLARR_URL": "http://127.0.0.1:1"}, action="test_prowlarr"
    )
    assert result["success"] is False
    assert "address changed" in result["message"]

with subtest("a converged apply does not restart Shelfmark"):
    machine.succeed("systemctl stop shelfmark-config.timer")
    invocation = machine.succeed("systemctl show shelfmark.service -p InvocationID --value")
    files = "/var/lib/shelfmark/settings.json /var/lib/shelfmark/plugins/prowlarr_config.json"
    timestamps = machine.succeed(f"stat -c %y {files}")
    machine.succeed("systemctl start shelfmark-config.service")
    assert machine.succeed("systemctl show shelfmark.service -p InvocationID --value") == invocation
    assert machine.succeed(f"stat -c %y {files}") == timestamps
    assert settings("general")["SEARCH_PAGE_TITLE"]["value"] == "Declarative library"

with subtest("settings persist across a Shelfmark restart"):
    machine.succeed("systemctl restart shelfmark.service")
    machine.wait_for_open_port(8084)
    assert settings("general")["SEARCH_PAGE_TITLE"]["value"] == "Declarative library"
    assert settings("advanced")["MAIN_LOOP_SLEEP_TIME"]["value"] == 9
