{ pkgs, ... }:
let
  fixture = pkgs.writeText "control-plane.py" ''
    import json
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pathlib import Path
    from urllib.parse import urlsplit

    class ControlPlane(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer " + Path("/run/key").read_text().strip():
                self.send_error(401)
                return
            if urlsplit(self.path).path.endswith("/poll"):
                Path("/run/polled").touch()
                time.sleep(1)
                self.send_response(204)
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({}).encode())

    HTTPServer(("127.0.0.1", 9000), ControlPlane).serve_forever()
  '';
in
{
  imports = [ ../../../nixos/_mixins/workstation/tunnel.nix ];

  host.workstation = {
    tunnelId = "tunnel_0123456789abcdef0123456789abcdef";
    runtimeKeyFile = "/run/key";
  };
  systemd.tmpfiles.rules = [ "f /run/key 0400 root root - first-key" ];
  systemd.services = {
    workstation-tunnel.environment.CONTROL_PLANE_BASE_URL = "http://127.0.0.1:9000";
    control-plane = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python ${fixture}";
    };
  };
}
