# ruff: noqa: F821

import re

base = "http://127.0.0.1:8080/v1/api/"
key = "0123456789abcdef0123456789abcdef"
probe = f"curl -fsS -H 'Authorization: Bearer {key}' {base}backends"


def login(password):
    data = json.dumps({"username": "owner", "password": password})
    return f"curl -fsS --json {shlex.quote(data)} {base}system/auth/login"


with subtest("Serve the application and start the scheduler"):
    machine.wait_for_unit("watchstate.service")
    machine.wait_for_unit("watchstate-worker.service")
    machine.wait_until_succeeds(probe)
    page = machine.succeed("curl -fsS http://127.0.0.1:8080/")
    script = re.search(r"/assets/[\w.-]+\.js", page)
    assert script, page[:500]
    machine.succeed(f"curl -fsS http://127.0.0.1:8080{script.group()} -o /dev/null")
    machine.wait_until_succeeds(
        f"curl -fsS -H 'Authorization: Bearer {key}' {base}system/scheduler | jq -e .status"
    )


with subtest("A saved password cannot override a rotated secret"):
    assert json.loads(machine.succeed(login("original-password")))["token"]
    machine.succeed(
        "systemctl stop watchstate",
        "cd /var/lib/watchstate/config && "
        "grep '^WS_SYSTEM_PASSWORD=' /run/watchstate-auth/auth.env >> .env && "
        "chown watchstate:watchstate .env",
        "echo rotated-password > /run/secrets/watchstate/system/password",
        "systemctl restart watchstate-password-env",
        "systemctl start watchstate",
    )
    machine.wait_until_succeeds(probe)
    machine.fail(login("original-password"))
    assert json.loads(machine.succeed(login("rotated-password")))["token"]


def backend(updates=None):
    command = ["curl", "-fsS", "-H", f"Authorization: Bearer {key}", base + "backend/source"]
    if updates:
        command += ["-X", "PATCH", "--json", json.dumps(updates)]
    return json.loads(machine.succeed(shlex.join(command)))


with subtest("Configure a new Jellyfin backend"):
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8096/Startup/FirstUser")
    token = ""
    owner = api("Startup/FirstUser")
    api("Startup/Complete", method="POST")
    token = api("Users/AuthenticateByName", "POST", {"Username": owner["Name"]})["AccessToken"]
    viewer = api("Users/New", "POST", {"Name": "viewer"})
    api("Auth/Keys?app=WatchState", "POST")
    service_key = next(
        k["AccessToken"] for k in api("Auth/Keys")["Items"] if k["AppName"] == "WatchState"
    )
    machine.succeed(
        f"echo {shlex.quote(service_key)} > /run/secrets/watchstate/jellyfinApiKey",
        "systemctl start watchstate-config",
    )
    created = backend()
    assert created["user"] == viewer["Id"]
    assert created["uuid"] == api("System/Info")["Id"]
    assert created["options"]["DISABLE_MARK_UNPLAYED"]
    assert created["options"]["client"]["http_version"] == 1.1

with subtest("Repair drift without resetting sync history"):
    backend(
        [
            {"key": "import.enabled", "value": False},
            {"key": "import.lastSync", "value": 1700000000},
            {"key": "options.client.timeout", "value": 42},
        ]
    )
    drifted = backend()
    assert not drifted["import"]["enabled"] and drifted["import"]["lastSync"]
    machine.succeed("systemctl restart watchstate-config")
    repaired = backend()
    assert repaired["import"]["enabled"] and repaired["export"]["enabled"]
    assert repaired["import"]["lastSync"] == drifted["import"]["lastSync"]
    assert repaired["options"]["client"]["timeout"] == 42
    machine.succeed("systemctl restart watchstate-config")
    assert backend() == repaired

with subtest("Queue a Jellyfin webhook and process it after a restart"):
    machine.succeed("systemctl stop watchstate-worker")
    event = {
        "ServerId": created["uuid"],
        "UserId": viewer["Id"],
        "NotificationType": "PlaybackStop",
        "ItemType": "Movie",
        "ItemId": "a" * 32,
        "Played": True,
        "provider_imdb": "tt1234567",
    }
    queued = "redis-cli XLEN watchstate:events"
    before = int(machine.succeed(queued))
    machine.succeed(
        f"curl -fsS -A Jellyfin-Server/10.11 --json {shlex.quote(json.dumps(event))} {WEBHOOK}"
    )
    pending = int(machine.succeed(queued))
    assert pending > before
    machine.succeed("systemctl stop watchstate redis-watchstate")
    machine.succeed("systemctl start redis-watchstate")
    assert int(machine.succeed(queued)) == pending
    machine.succeed("systemctl start watchstate")
    machine.wait_for_unit("watchstate-worker.service")
    machine.wait_until_succeeds(f"test $({queued}) -eq 0", timeout=150)
    assert backend()["uuid"] == created["uuid"]

with subtest("Restore the library and backend settings from the backup"):
    machine.succeed("systemctl start watchstate-native-backup")
    machine.succeed("systemctl stop watchstate redis-watchstate")
    machine.succeed(
        "mv /var/lib/watchstate /var/lib/watchstate-before-restore",
        "install -d -m 0700 -o watchstate -g watchstate /var/lib/watchstate",
        "tar -xzf /backup/watchstate-backup-*.tar.gz -C /var/lib/watchstate --strip-components=1",
        "runuser -u watchstate -- sqlite3 /var/lib/watchstate/db/watchstate_v02.db "
        "'PRAGMA integrity_check' | grep -qx ok",
        "systemctl start watchstate",
    )
    machine.wait_until_succeeds(probe)
    assert backend()["uuid"] == created["uuid"]
    assert backend()["user"] == viewer["Id"]
