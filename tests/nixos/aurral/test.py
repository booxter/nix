# ruff: noqa: F821
# NixOS test-driver globals and Nix-generated constants are prepended at evaluation.

import json
import shlex


def command(arguments):
    return " ".join(shlex.quote(str(argument)) for argument in arguments)


def request(path, *, data=None, user=None, method=None):
    arguments = [CURL, "--silent", "--show-error", "--fail-with-body"]
    if method is not None:
        arguments += ["--request", method]

    if user is not None:
        arguments += ["--header", f"x-forwarded-user: {user}"]
    if data is not None:
        arguments += [
            "--header",
            "content-type: application/json",
            "--data",
            json.dumps(data),
        ]
    arguments.append(f"{AURRAL_URL}{path}")
    return json.loads(machine.succeed(command(arguments)))


def status(path, *, data=None, user=None):
    arguments = [
        CURL,
        "--silent",
        "--output",
        "/dev/null",
        "--write-out",
        "%{http_code}",
    ]
    if user is not None:
        arguments += ["--header", f"x-forwarded-user: {user}"]
    if data is not None:
        arguments += [
            "--header",
            "content-type: application/json",
            "--data",
            json.dumps(data),
        ]
    arguments.append(f"{AURRAL_URL}{path}")
    return int(machine.succeed(command(arguments)))


start_all()
machine.wait_for_unit("fake-lidarr.service")
machine.wait_until_succeeds(
    command(
        [
            CURL,
            "--fail",
            "--silent",
            "--show-error",
            "--header",
            f"X-Api-Key: {LIDARR_API_KEY}",
            f"{LIDARR_URL}/api/v1/system/status",
        ]
    )
)
machine.wait_for_unit("aurral.service")
machine.wait_for_open_port(3001)

with subtest("serves the application and reports a live backend"):
    assert request("/api/health/live")["status"] == "ok"
    machine.succeed(command([CURL, "--fail", "--silent", f"{AURRAL_URL}/"]))

with subtest("automatically completes proxy onboarding"):
    machine.wait_for_unit("multi-user.target")
    bootstrap = request("/api/health/bootstrap")
    assert bootstrap["onboardingRequired"] is False
    assert bootstrap["proxyAuthEnabled"] is True

with subtest("maps trusted proxy users to configured roles"):
    assert status("/api/auth/me") == 401
    admin = request("/api/auth/me", user="admin")["user"]
    listener = request("/api/auth/me", user="listener")["user"]
    assert (admin["username"], admin["role"]) == ("admin", "admin")
    assert (listener["username"], listener["role"]) == ("listener", "user")


def check_config():
    settings = request("/api/settings", user="admin")
    assert settings["downloadFolderPath"] == "/srv/media/library/flows"
    assert not settings["security"]["localNetworkBypass"]["enabled"]
    assert settings["qualityProfile"]["cutoff"] == "flac-standard"
    assert settings["integrations"]["ytdlp"]["priority"] == 45
    ticketmaster = settings["integrations"]["ticketmaster"]
    assert ticketmaster["searchRadiusMiles"] == 50
    assert ticketmaster["apiKey"] == "ticketmaster-test"
    folders = request("/api/library/files/read-only-folders", user="admin")["folders"]
    assert [folder["path"] for folder in folders if folder["readable"]] == [
        "/srv/media/library/music"
    ]
    plugins = request("/api/plugins", user="admin")["plugins"]
    lidarr = next(plugin for plugin in plugins if plugin["id"] == "lidarr")
    assert lidarr["enabled"] and lidarr["ready"] and lidarr["priority"] == 30
    assert lidarr["settings"]["url"] == LIDARR_URL
    assert lidarr["settings"]["apiKey"] == LIDARR_API_KEY
    assert any(cap["key"] == "downloadSource" and cap["enabled"] for cap in lidarr["capabilities"])
    result = request("/api/plugins/lidarr/test", method="POST", user="admin")
    assert result["message"] == "Connected to Lidarr test", result


with subtest("connects to Lidarr and repairs drift without resetting user preferences"):
    check_config()
    request(
        "/api/settings",
        user="admin",
        data={
            "dateTimeFormat": "day-first",
            "integrations": {"ticketmaster": {"apiKey": "stale"}, "ytdlp": {"priority": 10}},
        },
    )

    request(
        "/api/plugins/lidarr",
        method="PUT",
        user="admin",
        data={
            "enabled": False,
            "settings": {"apiKey": "stale"},
            "capabilities": {"downloadSource": False},
        },
    )
    machine.succeed("systemctl start apinix-aurral.service")
    check_config()
    assert request("/api/settings", user="admin")["dateTimeFormat"] == "day-first"

with subtest("service identities can access shared storage"):
    machine.succeed("runuser --user aurral -- touch /srv/media/library/flows/aurral")
    machine.succeed("touch /srv/media/library/music/aurral-source")
    machine.succeed("runuser --user aurral -- test -r /srv/media/library/music/aurral-source")
    service_pid = machine.succeed(
        "systemctl show --property MainPID --value aurral.service"
    ).strip()
    service_library = f"/proc/{service_pid}/root/srv/media/library/music"
    machine.succeed(command(["test", "-r", f"{service_library}/aurral-source"]))
    machine.fail(command(["touch", f"{service_library}/aurral-unexpected-write"]))
    machine.succeed("test -f /var/lib/aurral/aurral.db")

with subtest("configuration and state survive restart"):
    machine.succeed("systemctl restart aurral.service")
    machine.wait_for_unit("aurral.service")
    machine.wait_for_open_port(3001)
    assert request("/api/health/bootstrap")["onboardingRequired"] is False
    assert request("/api/auth/me", user="admin")["user"]["role"] == "admin"
    assert machine.succeed("apinix-aurral-preview").strip() == "No changes"
    check_config()
