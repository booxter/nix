# ruff: noqa: F821

base = "http://127.0.0.1:8080/v1/api/"
key = "0123456789abcdef0123456789abcdef"
probe = f"curl -fsS -H 'Authorization: Bearer {key}' {base}backends"


def login(password):
    data = json.dumps({"username": "owner", "password": password})
    return f"curl -fsS --json {shlex.quote(data)} {base}system/auth/login"


machine.wait_for_unit("podman-watchstate.service")
machine.wait_until_succeeds(probe)
with subtest("A saved password cannot override a rotated secret"):
    assert json.loads(machine.succeed(login("original-password")))["token"]
    machine.succeed(
        "systemctl stop podman-watchstate",
        "cd /var/lib/watchstate/config && "
        "grep '^WS_SYSTEM_PASSWORD=' /run/watchstate-auth/auth.env >> .env && "
        "chown watchstate:watchstate .env",
        "echo rotated-password > /run/secrets/watchstate/system/password",
        "systemctl restart watchstate-password-env",
        "systemctl start podman-watchstate",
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
