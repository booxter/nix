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
    machine.succeed("systemctl start apinix-audiobookshelf.service")


machine.start()
machine.wait_until_succeeds("curl -fsS http://127.0.0.1:9292/status")
token = ""
credentials = {"username": "root", "password": "test-password"}

with subtest("Apply authentication, server settings and library configuration"):
    reconcile()
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:9292/status")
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
    assert not library["settings"]["audiobooksOnly"]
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

with subtest("Defer the entire device list until the reader signs in via OpenID"):
    mail = api("api/emails/settings")["settings"]
    assert mail["host"] == "smtp.example.test"
    assert mail["pass"] == "smtp-test"
    assert mail["user"] == "books"
    assert mail["fromAddress"] == "books@example.test"
    assert not mail["ereaderDevices"]
    machine.succeed("apinix-audiobookshelf-preview | grep -F 'waiting for OpenID login'")

    # Seed the link normally created by the external identity provider.
    api("api/users", "POST", {"username": "reader", "password": "reader-test-password"})
    machine.succeed("systemctl stop audiobookshelf")
    link = (
        "UPDATE users SET extraData=json_set(extraData, '$.authOpenIDSub', 'subject') "
        "WHERE username='reader'"
    )
    machine.succeed(f"sqlite3 /srv/audiobookshelf/config/absdatabase.sqlite {shlex.quote(link)}")
    machine.succeed("systemctl start audiobookshelf")
    reconcile()
    token = api("login", "POST", credentials)["user"]["accessToken"]
    users = api("api/users")["users"]
    (device,) = api("api/emails/settings")["settings"]["ereaderDevices"]
    assert device["availabilityOption"] == "specificUsers"
    assert set(device["users"]) == {user["id"] for user in users}
    assert len(device["users"]) == 2

with subtest("Reapplying preserves the library and does not restart the server"):
    pid = "systemctl show -p MainPID --value audiobookshelf.service"
    before = machine.succeed(pid)
    reconcile()
    assert machine.succeed(pid) == before
    (current,) = api("api/api-keys")["apiKeys"]
    assert current["id"] == key["id"]
    assert api("api/libraries")["libraries"][0]["id"] == library["id"]
    machine.succeed("apinix-audiobookshelf-preview | grep -Fx 'No changes'")

with subtest("The declared backup paths cover the archive containing the database"):
    (backup,) = api("api/backups", "POST")["backups"]
    archive = PurePosixPath(backup["fullPath"])
    assert any(archive.is_relative_to(path) for path in BACKUP_PATHS), (archive, BACKUP_PATHS)
    machine.succeed(f"unzip -t {shlex.quote(str(archive))} absdatabase.sqlite")
