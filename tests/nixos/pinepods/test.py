# ruff: noqa: F821
# NixOS test-driver globals and Nix-generated constants are prepended at evaluation.

import json
import shlex
from urllib.parse import urlsplit

base = "http://127.0.0.1:8040/api/data"


def login(credentials: str) -> dict:
    return json.loads(machine.succeed(f"curl -sf -u {credentials} {base}/get_key"))


def request(
    account: dict, endpoint: str, payload: dict | None = None, *, method: str | None = None
):
    args = ["curl", "-sS", "--fail-with-body", "-H", "Api-Key: " + account["retrieved_key"]]
    if method:
        args.extend(["-X", method])
    if payload is not None:
        args.extend(["--json", json.dumps(payload)])
    body = machine.succeed(shlex.join([*args, f"{base}/{endpoint}"]))
    return json.loads(body) if body else None


def check_server_policy() -> None:
    assert request(owner, "self_service_status")["status"] is False
    assert request(owner, "update_services")["podping"]["enabled"] is False
    response = request(owner, "ytdlp_settings")
    assert response["version"] == YT_DLP_VERSION, response
    ytdlp = response["settings"]
    assert ytdlp["auto_update"] is False and ytdlp["channel"] == "stable", ytdlp
    assert request(owner, "download_metadata_settings") == {
        "folder_cover": False,
        "episode_cover": False,
        "metadata_sidecar": False,
        "metadata_format": "both",
        "metadata_subfolder": True,
    }


def subscribe(account: dict, name: str) -> int:
    user_id = account["user_id"]
    request(
        account,
        "add_local_podcast",
        {
            "user_id": user_id,
            "directory_path": f"/opt/pinepods/local-media/{name}",
            "podcast_name": name,
        },
    )
    podcasts = request(account, f"return_pods/{user_id}")["pods"]
    return next(p["podcastid"] for p in podcasts if p["podcastname"] == name)


def preferences(account: dict, podcast_id: int) -> dict:
    user_id = account["user_id"]
    query = f"user_id={user_id}&podcast_id={podcast_id}"
    ids = {"user_id": user_id, "podcast_id": podcast_id}
    return {
        "auto_download": request(account, "get_auto_download_status", ids)["auto_download"],
        **{
            name: request(account, f"get_{name}?{query}")["enabled"]
            for name in ("auto_transcribe", "auto_ad_detect", "ad_skip_auto_activate")
        },
    }


def enforce_subscriptions() -> None:
    status, _ = machine.execute("systemctl start pinepods-subscriptions.service")
    assert status == 0, machine.succeed("journalctl -u pinepods-subscriptions.service --no-pager")


start_all()

with subtest("Start PinePods and bootstrap the administrator"):
    ollama.wait_for_unit("nginx.service")
    machine.wait_for_unit("podman-pinepods.service")
    machine.succeed(f"curl -sf http://127.0.0.1:8040/api/health | {JQ} -e '.status == \"healthy\"'")
    machine.wait_for_unit("pinepods-bootstrap-admin.service")
    machine.succeed(
        "curl -sf http://127.0.0.1:8040/api/data/self_service_status"
        f" | {JQ} -e '.first_admin_created == true'"
    )

with subtest("Allow downloads while keeping yt-dlp read-only"):
    machine.succeed("runuser -u pinepods -- test -w /srv/podcasts/podcasts/pinepods")
    error = machine.fail("""podman exec --user 0 pinepods sh -c 'touch "$YTDLP_PATH.new"' 2>&1""")
    assert "Read-only file system" in error, error

with subtest("Sign in as the owner and wait for AI services"):
    machine.wait_for_unit("pinepods-config.service")
    owner = login("owner:test-password")
    api = "curl -sf -H " + shlex.quote("Api-Key: " + owner["retrieved_key"])
    machine.wait_until_succeeds(
        f"{api} {base}/ai_status | {JQ} -e "
        "'.available and .transcription_ready and .ad_removal_ready'"
    )

with subtest("Keep the API, AI service and Ollama tunnel private"):
    # Check both the host's LAN address and an explicit route to the private listeners.
    ollama.succeed("getent hosts podcast-node")
    settings = request(owner, "ai_settings")["settings"]
    tunnel = urlsplit(settings["llm_url"])
    assert tunnel.hostname and tunnel.port, tunnel
    host_address = ollama.succeed("getent ahostsv4 podcast-node").split()[0]
    ollama.succeed(f"ip route replace {tunnel.hostname}/32 via {host_address}")
    for port in (8040, 8100, tunnel.port):
        ollama.fail(f"nc -z -w 2 podcast-node {port}")
    ollama.fail(f"nc -z -w 2 {tunnel.hostname} {tunnel.port}")

with subtest("Allow outbound connections for feed updates"):
    # The app also needs outbound connectivity for fetching feeds. Use the second VM
    # so this exercises the container's external route without depending on the internet.
    remote_address = machine.succeed("getent ahostsv4 ollama").split()[0]
    machine.succeed(
        "nsenter --net --target "
        + machine.succeed("podman inspect -f '{{.State.Pid}}' pinepods").strip()
        + f" -- timeout 5 bash -c 'true > /dev/tcp/{remote_address}/443'"
    )

with subtest("Discover the configured model through the Ollama tunnel"):
    assert settings["llm_backend"] == "remote", settings
    assert settings["llm_model"] == "test-model", settings
    assert not settings["has_api_key"], settings

    models = json.loads(
        machine.succeed(
            f"{api} --get --data-urlencode "
            + shlex.quote("remote_url=" + settings["llm_url"])
            + f" {base}/ai_models"
        )
    )
    assert models["models"]["llm_remote"] == ["test-model"], models

with subtest("Keep transcription running across a tunnel restart"):
    machine.succeed("systemctl restart stunnel.service")
    machine.succeed("systemctl is-active podman-pinepods-ai.service")

with subtest("Repair managed settings and preserve transcription preferences"):
    check_server_policy()
    request(owner, "enable_disable_self_service", method="POST")
    request(owner, "update_services/podping", {"enabled": True}, method="PUT")
    request(owner, "ytdlp_settings", {"auto_update": True, "channel": "nightly"})
    metadata = request(owner, "download_metadata_settings")
    request(owner, "download_metadata_settings", {**metadata, "folder_cover": True})
    assert request(owner, "self_service_status")["status"]
    assert request(owner, "update_services")["podping"]["enabled"]
    assert request(owner, "ytdlp_settings")["settings"]["auto_update"]
    assert request(owner, "download_metadata_settings")["folder_cover"]
    del settings["has_api_key"]
    request(
        owner, "ai_settings", {**settings, "llm_model": "drift", "whisper_compute_type": "float32"}
    )
    request(owner, "enable_disable_downloads", method="POST")
    assert request(owner, "download_status") is False

    machine.succeed("systemctl restart pinepods-config.service")
    check_server_policy()
    restored = request(owner, "ai_settings")["settings"]
    assert restored["llm_model"] == "test-model", restored
    assert restored["whisper_compute_type"] == "float32", restored
    assert request(owner, "download_status") is True

    machine.succeed("systemctl restart pinepods-config.service")
    check_server_policy()
    assert request(owner, "ai_settings")["settings"] == restored
    assert request(owner, "download_status") is True

with subtest("Apply subscription preferences to the owner"):
    request(
        owner,
        "add_user",
        {
            "username": "listener",
            "fullname": "Listener",
            "email": "listener@example.invalid",
            # PinePods expects clients to hash the password before creating an account.
            "hash_pw": "$argon2id$v=19$m=65536,t=3,p=4$c8GHIgNgc24tvPuP0e/pVg$"
            "H1hYAU7kUQERht8Gi6yuq4u5a3fFE7T6uEup4HGdD+Q",
        },
    )
    listener = login("listener:listener-password")
    other = subscribe(listener, "other")
    original = preferences(listener, other)

    desired = {
        "auto_download": True,
        "auto_transcribe": True,
        "auto_ad_detect": True,
        "ad_skip_auto_activate": False,
    }
    assert original != desired
    first = subscribe(owner, "first")
    enforce_subscriptions()
    assert preferences(owner, first) == desired

with subtest("Back up the live library after recording playback progress"):
    episode_query = f"podcast_episodes?user_id={owner['user_id']}&podcast_id={first}"
    episode = request(owner, episode_query)["episodes"][0]
    request(
        owner,
        "record_listen_duration",
        {"user_id": owner["user_id"], "episode_id": episode["Episodeid"], "listen_duration": 15},
    )
    machine.succeed("systemctl start pinepods-backup.service")

with subtest("Reconcile new and changed subscriptions only for the owner"):
    later = subscribe(owner, "later")
    request(
        owner,
        "adjust_ad_skip_auto_activate",
        {"user_id": owner["user_id"], "podcast_id": first, "enabled": True},
    )
    assert preferences(owner, first)["ad_skip_auto_activate"]
    enforce_subscriptions()
    assert preferences(owner, first) == preferences(owner, later) == desired
    assert preferences(listener, other) == original

with subtest("Preserve subscriptions and the API key across container recreation"):
    key_digest = "sha256sum /var/lib/pinepods-reconcile/api-key"
    before_restart = machine.succeed(key_digest)
    machine.succeed("systemctl start pinepods-subscriptions.timer")
    machine.succeed("systemctl is-active pinepods-subscriptions.timer")

    machine.succeed("systemctl stop podman-pinepods.service podman-pinepods-ai.service")
    machine.succeed("systemctl start podman-pinepods.service")
    machine.wait_until_succeeds(f"{api} {base}/ai_status | {JQ} -e '.available'")
    assert preferences(owner, later) == desired
    enforce_subscriptions()
    assert machine.succeed(key_digest) == before_restart
    check_server_policy()

with subtest("Restore subscriptions and playback progress from the snapshot"):
    # Restore the live snapshot without carrying over the newer database's WAL.
    machine.succeed("systemctl stop pinepods-subscriptions.timer podman-pinepods.service")
    machine.succeed("mv /var/lib/pinepods /var/lib/pinepods-after-backup")
    machine.succeed("install -d -m 0700 -o pinepods -g media /var/lib/pinepods")
    machine.succeed(
        "install -m 0600 -o pinepods -g media "
        "/var/lib/pinepods-backup/latest/pinepods.db /var/lib/pinepods/"
    )
    machine.succeed("systemctl start pinepods-config.service")

    pods = request(owner, f"return_pods/{owner['user_id']}")["pods"]
    assert [pod["podcastid"] for pod in pods] == [first], pods
    assert request(owner, episode_query)["episodes"][0]["Listenduration"] == 15
    assert preferences(owner, first) == desired
    assert preferences(listener, other) == original
