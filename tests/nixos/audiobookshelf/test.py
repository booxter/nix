# ruff: noqa: F821
import json
import shlex
from datetime import timedelta
from pathlib import PurePosixPath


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
machine.succeed("install -m600 /dev/null /run/api-token")

with subtest("Apply authentication, server settings and library configuration"):
    machine.succeed("systemctl start --no-block audiobookshelf-reconcile.service")
    machine.wait_until_succeeds(
        "test $(systemctl show -p NRestarts --value audiobookshelf-reconcile.service) -ge 2",
        timeout=60,
    )
    token = api("login", "POST", credentials)["user"]["accessToken"]
    (key,) = api("api/api-keys")["apiKeys"]
    assert key["isActive"]
    auth = api("api/auth-settings")
    assert auth["authOpenIDClientID"] == "books"
    assert auth["authOpenIDClientSecret"] == "test-secret"
    settings = api("api/authorize", "POST")["serverSettings"]
    assert settings["backupSchedule"] == "15 4 * * *"
    assert settings["scannerFindCovers"]
    (library,) = api("api/libraries")["libraries"]
    assert library["settings"]["hideSingleBookSeries"]
    assert library["settings"]["markAsFinishedPercentComplete"] == 95
    assert library["name"] == "Books"
    assert library["folders"][0]["fullPath"] == "/srv/books"

with subtest("Extract a JPEG cover from the first page of a PDF"):
    library_url = f"api/libraries/{library['id']}"
    api(f"{library_url}/scan", "POST")
    retry(lambda _: bool(api(f"{library_url}/items")["results"]), timeout=timedelta(seconds=30))
    (book,) = api(f"{library_url}/items")["results"]
    cover = book["media"]["coverPath"]
    assert cover.endswith(".jpg")
    machine.succeed(f"test -s {shlex.quote(cover)}")

with subtest("Device grants wait for missing accounts across retries"):
    assert not api("api/emails/settings")["settings"]["ereaderDevices"]
    # Simulate the account appearing after its first SSO login.
    api("api/users", "POST", {"username": "reader", "password": "reader-test-password"})
    users = api("api/users")["users"]
    reader_id = next(user["id"] for user in users if user["username"] == "reader")
    retry(
        lambda _: bool(api("api/emails/settings")["settings"]["ereaderDevices"]),
        timeout=timedelta(seconds=30),
    )
    mail = api("api/emails/settings")["settings"]
    assert mail["host"] == "smtp.example.test"
    assert mail["pass"] == "smtp-test"
    (device,) = mail["ereaderDevices"]
    assert device["availabilityOption"] == "specificUsers"
    assert device["users"] == [reader_id]

    # The API exposes the grant before the retry exits. A new start would join it.
    machine.wait_until_succeeds(
        "systemctl show -P ActiveState audiobookshelf-reconcile.service | grep -Fx inactive",
        timeout=30,
    )

with subtest("Reapplying preserves the library and does not restart the server"):
    pid = "systemctl show -p MainPID --value audiobookshelf.service"
    before = machine.succeed(pid)
    reconcile()
    assert machine.succeed(pid) == before
    (current,) = api("api/api-keys")["apiKeys"]
    assert current["id"] == key["id"]
    assert api("api/libraries")["libraries"][0]["id"] == library["id"]
    journal = machine.succeed("journalctl -u audiobookshelf-reconcile -o cat")
    assert "OIDC=unchanged, settings=unchanged, libraries=0 updated" in journal
    assert "mail settings unchanged" in journal

with subtest("The declared backup paths cover the archive containing the database"):
    (backup,) = api("api/backups", "POST")["backups"]
    archive = PurePosixPath(backup["fullPath"])
    assert any(archive.is_relative_to(path) for path in BACKUP_PATHS), (archive, BACKUP_PATHS)
    machine.succeed(f"unzip -t {shlex.quote(str(archive))} absdatabase.sqlite")
