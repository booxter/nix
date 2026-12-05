# ruff: noqa: F821
# The NixOS test driver supplies machine, start_all, and subtest.

import json
import shlex

start_all()
machine.wait_for_unit("shelfmark.service")
machine.wait_for_unit("shelfmark-config.timer")


def api(path, values=None, *, method="POST", reader=False, check=True):
    command = [
        "curl",
        "--silent",
        "--show-error",
    ]
    if reader:
        command.extend(["-b", "/run/reader.cookies", "-c", "/run/reader.cookies"])
    else:
        command.extend(["-H", "X-Api-Key: test-api-key"])
    if check:
        command.append("--fail")
    if values is not None:
        command.extend(
            [
                "-X",
                method,
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps(values),
            ]
        )
    command.append(f"http://127.0.0.1:8084{path}")
    return json.loads(machine.succeed(shlex.join(command)))


def request(tab, values=None, action=None):
    path = f"/api/settings/{tab}"
    if action:
        path += f"/action/{action}"
    return api(path, values, method="POST" if action else "PUT", check=action is None)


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

with subtest("readers can download through Prowlarr and request a missing book"):
    api("/api/admin/users", {"username": "admin", "password": "test-admin", "role": "admin"})
    api("/api/admin/users", {"username": "reader", "password": "test-reader", "role": "user"})
    api("/api/auth/login", {"username": "reader", "password": "test-reader"}, reader=True)

    policy = api("/api/request-policy", reader=True)
    assert policy["requests_enabled"] is True
    assert policy["allow_book_request_with_download"] is True
    assert policy["defaults"] == {"ebook": "download", "audiobook": "download"}
    for source in policy["source_modes"]:
        mode = "download" if source["source"] == "prowlarr" else "blocked"
        assert set(source["modes"].values()) == {mode}

    release = {
        "source": "prowlarr",
        "source_id": "policy-test",
        "title": "Immediate download",
        "author": "Test Author",
        "format": "epub",
        "content_type": "ebook",
        "download_url": "http://127.0.0.1:9/unavailable",
    }
    assert api("/api/releases/download", release, reader=True)["status"] == "queued"

    pending = api(
        "/api/requests",
        {
            "context": {"source": "*", "content_type": "ebook", "request_level": "book"},
            "book_data": {
                "provider": "hardcover",
                "provider_id": "missing-book",
                "title": "A book not available yet",
                "author": "Test Author",
            },
        },
        reader=True,
    )
    assert pending["status"] == "pending"

with subtest("other sources are unavailable and direct API downloads are denied"):
    sources = api("/api/release-sources", reader=True)
    assert {source["name"] for source in sources if source["enabled"]} == {"prowlarr"}
    blocked = api(
        "/api/releases/download",
        {"source": "direct_download", "source_id": "policy-test", "content_type": "ebook"},
        reader=True,
        check=False,
    )
    assert blocked["code"] == "policy_blocked"
    automatic = settings("hardcover_sync")
    assert automatic["AUTO_DOWNLOAD_ENABLED"]["value"] is True
    assert automatic["HARDCOVER_SYNC_ENABLED"]["value"] is False
    for key in ("AUTO_DOWNLOAD_SOURCE_PRIORITY", "AUTO_DOWNLOAD_EBOOK_SOURCE_PRIORITY"):
        assert automatic[key]["value"] == [{"id": "prowlarr", "enabled": True}]
