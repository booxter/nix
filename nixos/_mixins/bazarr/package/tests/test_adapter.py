import json
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs

import pytest
from bazarr_config.adapter import Manifest, apply, preview
from bazarr_config.service import main


class Server:
    def __init__(self):
        self.profiles = [
            {
                "name": "Old",
                "profileId": 7,
                "items": [{"id": 4, "language": "en"}],
                "cutoff": 4,
                "tag": "keep",
            },
            {"name": "Other", "profileId": 9},
        ]
        self.settings = {
            "general": {"upgrade_subs": False, "path_mappings": [], "movie_default_profile": ""},
            "notifications": {"providers": [{"name": "Local", "enabled": False, "url": "private"}]},
            "sonarr": {"apikey": "previous"},
            "radarr": {},
        }
        self.languages = [{"code2": "en", "enabled": True}, {"code2": "cs", "enabled": False}]
        self.saved = []

    def get(self, route):
        return deepcopy(
            {
                "settings": self.settings,
                "languages": self.languages,
                "languages/profiles": self.profiles,
            }[route]
        )

    def save(self, form):
        self.saved.append(form)


def test_profiles_are_merged_by_name():
    api = Server()
    config = Manifest(
        languages=["cs", "en"],
        profiles={"Old": {"originalFormat": 1}, "New": {"items": [{"id": 1, "language": "cs"}]}},
        defaults={"movie": "New"},
        notifications={"Local": True},
        settings={"general": {"path_mappings": [["/a", "/b"]]}},
    )
    plan = preview(api, config)
    profiles = json.loads(plan.form["languages-profiles"])
    assert profiles[:2] == [{**api.profiles[0], "originalFormat": 1}, api.profiles[1]]
    assert profiles[2]["profileId"] == 10
    assert plan.form["settings-general-movie_default_profile"] == "10"
    assert plan.form["settings-general-path_mappings"] == ["/a,/b"]
    assert plan.form["languages-enabled"] == ["cs", "en"]
    assert json.loads(plan.form["notifications-providers"][0]) == {
        "name": "Local",
        "enabled": True,
        "url": "private",
    }
    api.profiles.append({"name": "Concurrent", "profileId": 15})
    with pytest.raises(ValueError, match="changed"):
        apply(api, config, plan)
    assert not api.saved


@pytest.mark.parametrize(
    "values",
    [
        {"languages": ["unknown"]},
        {"profiles": {"Old": {"cutoff": 3}}},
        {"profiles": {"Missing": {}}},
        {"profiles": {"Old": {"profileId": 8}}},
        {"settings": {"general": {"unknown": 1}}},
        {"settings": {"general": {"path_mappings": [["/a,b", "/c"]]}}},
    ],
)
def test_bad_declaration(values):
    with pytest.raises(ValueError):
        preview(Server(), Manifest.model_validate(values))


def test_failed_readback():
    api = Server()
    desired = Manifest(settings={"general": {"upgrade_subs": True}})
    with pytest.raises(ValueError, match="read-back"):
        apply(api, desired, preview(api, desired))


def test_cli(tmp_path, capsys):
    api = Server()

    starting = True

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal starting
            if starting:
                starting = False
                self.send_error(503)
                return
            if self.headers["X-API-KEY"] != "test":
                self.send_error(401)
                return
            body = api.get(self.path.removeprefix("/api/system/"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self):
            fields = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            api.saved.append(fields)
            api.settings["general"]["upgrade_subs"] = fields["settings-general-upgrade_subs"] == [
                "true"
            ]
            api.settings["sonarr"]["apikey"] = fields["settings-sonarr-apikey"][0]
            self.send_response(204)
            self.end_headers()

    yaml = tmp_path / "config.yaml"
    yaml.write_text("auth:\n  apikey: test\n")
    secret = tmp_path / "sonarr"
    secret.write_text("private\n")
    config = tmp_path / "manifest"
    config.write_text(
        json.dumps(
            {
                "settings": {"general": {"upgrade_subs": True}},
                "secretFiles": {"sonarr": {"apikey": str(secret)}},
            }
        )
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            args = [
                "--config",
                str(config),
                "--yaml",
                str(yaml),
                "--url",
                f"http://127.0.0.1:{server.server_port}",
            ]
            assert main([*args, "--check"]) == 2
            assert not api.saved
            assert main(args) == 0
            assert main(args) == 0
            assert len(api.saved) == 1
            assert api.settings["sonarr"]["apikey"] == "private"
            assert "private" not in capsys.readouterr().out
            assert main([*args, "--export"]) == 0
            output = capsys.readouterr().out
            assert "private" not in output
            assert json.loads(output)["languages"] == ["en"]
            yaml.write_text("auth:\n  apikey: wrong\n")
            assert main(args) == 1
            secret.write_text("")
            assert main(args) == 1
        finally:
            server.shutdown()
            thread.join()
