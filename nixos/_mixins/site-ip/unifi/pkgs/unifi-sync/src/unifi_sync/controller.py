from dataclasses import dataclass
from urllib.parse import quote

from .client import UnifiLegacyClient
from .errors import UnifiError
from .isolation import Payload


@dataclass
class Controller:
    client: UnifiLegacyClient
    base: str

    @classmethod
    def connect(cls, client: UnifiLegacyClient, site: str) -> "Controller":
        matches = [s for s in client.list_sites() if s.get("internalReference") == site]
        if len(matches) != 1 or not matches[0].get("id"):
            raise UnifiError("missing or ambiguous controller site")
        return cls(client, "/integration/v1/sites/" + quote(matches[0]["id"], safe="") + "/")

    def list_all(self, path: str) -> list[Payload]:
        return self.client.list_paginated(self.base + path)

    def read(self, path: str) -> Payload:
        data = self.client.request_json("GET", self.base + path)
        if not isinstance(data, dict):
            raise UnifiError("invalid controller response")
        return data

    def write(self, method: str, path: str, body: Payload) -> None:
        self.client.request_json(method, self.base + path, body)
