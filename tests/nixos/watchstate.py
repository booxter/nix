# ruff: noqa: F821
import json
import shlex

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
