"""Verify the Grafana credential delivered to MCP."""

import os
from pathlib import Path

import httpx

IAM = "/apis/iam.grafana.app/v0alpha1"
ACCOUNTS = f"{IAM}/namespaces/default/serviceaccounts"


def check_viewer(client: httpx.Client) -> None:
    token = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "grafana-service-token"
    client.headers["Authorization"] = f"Bearer {token.read_text().strip()}"
    identity = client.get(f"{IAM}/whoami").raise_for_status().json()
    assert identity["role"] == "Viewer"
    assert identity["namespace"] == "default"
    client.get("/apis/folder.grafana.app/v1/namespaces/default/folders").raise_for_status()
    assert client.post(ACCOUNTS, json={}).status_code == 403


with httpx.Client(base_url="http://127.0.0.1:3000", headers={"Host": "grafana.home.arpa"}) as api:
    check_viewer(api)
