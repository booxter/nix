"""Bootstrap an isolated Grafana and verify the credential delivered to MCP."""

import os
import sys
from pathlib import Path

import httpx

IAM = "/apis/iam.grafana.app/v0alpha1"
ACCOUNTS = f"{IAM}/namespaces/default/serviceaccounts"


def bootstrap(client: httpx.Client) -> None:
    client.auth = ("admin", "admin")
    client.post(
        ACCOUNTS,
        json={
            "kind": "ServiceAccount",
            "apiVersion": "iam.grafana.app/v0alpha1",
            "metadata": {"name": "provisioner"},
            "spec": {"title": "Provisioner", "role": "Admin"},
        },
    ).raise_for_status()
    response = client.post(f"{ACCOUNTS}/provisioner/tokens", json={"tokenName": "apinix"})
    token = Path("/run/grafana-admin")
    token.touch(mode=0o600)
    token.write_text(response.raise_for_status().json()["token"])


def check_viewer(client: httpx.Client) -> None:
    token = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "grafana-service-token"
    client.headers["Authorization"] = f"Bearer {token.read_text().strip()}"
    identity = client.get(f"{IAM}/whoami").raise_for_status().json()
    assert identity["role"] == "Viewer"
    assert identity["namespace"] == "default"
    client.get("/apis/folder.grafana.app/v1/namespaces/default/folders").raise_for_status()
    assert client.post(ACCOUNTS, json={}).status_code == 403


with httpx.Client(base_url="http://127.0.0.1:3000", headers={"Host": "grafana.home.arpa"}) as api:
    if sys.argv[1] == "bootstrap":
        bootstrap(api)
    else:
        check_viewer(api)
