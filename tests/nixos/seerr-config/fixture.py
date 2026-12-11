"""Only Seerr's external peers are fixtures; its API and persistence are real."""

import argparse
import http.client
import json
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class FixtureServer(ThreadingHTTPServer):
    def __init__(self, port: int, kind: str) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.kind = kind
        self.mutations: list[dict[str, str]] = []


class Handler(BaseHTTPRequestHandler):
    server: FixtureServer

    def respond(self, value: object, status: int = 200) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def proxy(self, body: bytes) -> None:
        if self.path == "/__requests":
            self.respond(self.server.mutations)
            return

        if self.command not in {"GET", "HEAD"}:
            self.server.mutations.append({"method": self.command, "path": self.path})

        connection = http.client.HTTPConnection("127.0.0.1", 5055, timeout=30)
        try:
            connection.request(self.command, self.path, body, dict(self.headers))
            response = connection.getresponse()
            payload = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type"))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        finally:
            connection.close()

    def jellyfin(self, path: str, body: bytes) -> None:
        user = {
            "Id": "admin",
            "Name": "admin",
            "ServerId": "fixture-server",
            "Policy": {"IsAdministrator": True},
            "Configuration": {"GroupedFolders": []},
        }

        if path == "/Users/AuthenticateByName" and self.command == "POST":
            credentials = json.loads(body)
            if credentials != {"Username": "admin", "Pw": "test-password"}:
                self.respond({"error": "Invalid credentials"}, 401)
                return

            self.respond({"User": user, "AccessToken": "fixture-login-token"})
        elif path in {"/System/Info", "/System/Info/Public"}:
            self.respond({"Id": "fixture-server", "ServerName": "Fixture Jellyfin"})
        elif path == "/Auth/Keys":
            self.respond({"Items": [{"AppName": "Seerr", "AccessToken": "fixture-api-key"}]})
        elif path == "/Library/MediaFolders":
            self.respond(
                {
                    "Items": [
                        {
                            "Id": "movies",
                            "Name": "Movies",
                            "Type": "CollectionFolder",
                            "CollectionType": "movies",
                        },
                        {
                            "Id": "television",
                            "Name": "Television",
                            "Type": "CollectionFolder",
                            "CollectionType": "tvshows",
                        },
                    ]
                }
            )
        elif path == "/Users":
            self.respond([user])
        elif path in {"/Users/admin", "/Users/Me"}:
            self.respond(user)
        elif path.endswith("/Items"):
            self.respond({"Items": [], "TotalRecordCount": 0})
        else:
            self.respond({"error": f"Unexpected Jellyfin request: {path}"}, 404)

    def handle_request(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        path = urlsplit(self.path).path

        if self.server.kind == "proxy":
            self.proxy(body)
        elif self.server.kind == "jellyfin":
            self.jellyfin(path, body)
        elif self.command == "POST" and path == "/v4/login":
            self.respond(
                {
                    "status": "success",
                    "data": {"token": "header.eyJleHAiOjQxMDI0NDQ4MDB9.signature"},
                }
            )
        else:
            self.respond({"error": f"Unexpected TVDB request: {path}"}, 404)

    do_GET = handle_request
    do_POST = handle_request
    do_PUT = handle_request
    do_DELETE = handle_request


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["jellyfin", "proxy", "tvdb"])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--certificate")
    parser.add_argument("--key")
    arguments = parser.parse_args()

    server = FixtureServer(arguments.port, arguments.kind)
    if arguments.certificate:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(arguments.certificate, arguments.key)
        server.socket = context.wrap_socket(server.socket, server_side=True)

    server.serve_forever()


if __name__ == "__main__":
    main()
