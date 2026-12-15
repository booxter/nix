# ruff: noqa: F821
import json
import shlex


def api(path, method="GET", data=None):
    args = ["curl", "-fsS", "--max-time", "10", "-X", method]
    if token:
        args += ["-H", f"Authorization: Bearer {token}"]
    if data is not None:
        args += ["--json", json.dumps(data)]
    args.append(f"http://127.0.0.1:9292/{path}")
    result = machine.succeed(shlex.join(args))
    return json.loads(result) if result and result != "OK" else None


def reconcile():
    machine.succeed("systemctl start audiobookshelf-reconcile.service")


machine.start()
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:9292/status")
token = ""
credentials = {"username": "root", "password": "test-password"}
api("init", "POST", {"newRoot": credentials})
token = api("login", "POST", credentials)["user"]["accessToken"]
machine.succeed(f"printf %s {shlex.quote(token)} | install -m600 /dev/stdin /run/api-token")

with subtest("Apply authentication, server settings and library configuration"):
    reconcile()
    auth = api("api/auth-settings")
    assert auth["authOpenIDClientID"] == "books"
    assert auth["authOpenIDClientSecret"] == "test-secret"
    settings = api("api/authorize", "POST")["serverSettings"]
    assert settings["backupSchedule"] == "15 4 * * *"
    assert settings["scannerFindCovers"]
    (library,) = api("api/libraries")["libraries"]
    assert library["settings"]["hideSingleBookSeries"]
    assert library["name"] == "Books"
    assert library["folders"][0]["fullPath"] == "/srv/books"

with subtest("E-reader access is restricted to the configured account"):
    mail = api("api/emails/settings")["settings"]
    assert mail["host"] == "smtp.example.test"
    assert mail["pass"] == "smtp-test"
    (device,) = mail["ereaderDevices"]
    assert device["availabilityOption"] == "specificUsers"
    assert device["users"] == [api("api/authorize", "POST")["user"]["id"]]

with subtest("Reapplying preserves the library and does not restart the server"):
    pid = "systemctl show -p MainPID --value audiobookshelf.service"
    before = machine.succeed(pid)
    reconcile()
    assert machine.succeed(pid) == before
    assert api("api/libraries")["libraries"][0]["id"] == library["id"]
    journal = machine.succeed("journalctl -u audiobookshelf-reconcile -o cat")
    assert "OIDC=unchanged, settings=unchanged, libraries=0 updated" in journal
    assert "mail settings unchanged" in journal
