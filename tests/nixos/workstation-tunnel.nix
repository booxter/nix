{ inputs, pkgs, ... }:
let
  pki = import ./lib/tls-pki.nix {
    inherit pkgs;
    serverName = "machine";
    clients = {
      scraper = "prometheus-node-scraper";
      writer = "loki.machine";
    };
  };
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
pkgs.testers.runNixOSTest {
  name = "workstation-tunnel";
  containers.machine = { lib, ... }: {
    imports = [
      inputs.sops-nix.nixosModules.sops
      ./lib/sops.nix
      ../../nixos/_mixins/observability/prometheus-endpoints.nix
      ../../nixos/_mixins/workstation/identities.nix
      ../../nixos/_mixins/workstation/metrics.nix
      ../../nixos/_mixins/workstation/tunnel.nix
    ];
    options.host = {
      hardware.isLaptop = lib.mkOption { default = false; };
      site.lan.reservations.fana.address = lib.mkOption { default = "127.0.0.1"; };
      network.certificateDnsNames = lib.mkOption { default = [ "machine" ]; };
      observability.enable = lib.mkOption { default = true; };
      pki.authority.rootCaCertificate = lib.mkOption { default = "${pki}/ca.crt"; };
      pki.certificates = lib.mkOption { type = lib.types.attrs; };
      username = lib.mkOption { default = "operator"; };
      workstation.mcpPort = lib.mkOption { default = 8000; };
    };
    config = {
      testSupport.sops.sources = {
        prometheus-mtls-workstation-tunnel-server-crt = "${pki}/server.crt";
        prometheus-mtls-workstation-tunnel-server-key = "${pki}/server.key";
      };
      users.users.operator.isNormalUser = true;
      host.workstation = {
        tunnelId = "tunnel_0123456789abcdef0123456789abcdef";
        runtimeKeyFile = "/run/key";
      };
      systemd.tmpfiles.rules = [ "f /run/key 0400 root root - first-key" ];
      systemd.services = {
        workstation-tunnel.environment.CONTROL_PLANE_BASE_URL = "http://127.0.0.1:9000";
        workstation-mcp.serviceConfig = {
          User = "zoltar";
          ExecStart = "${lib.getExe pkgs.workstation-mcp} --http-port 8000";
        };
        control-plane = {
          wantedBy = [ "multi-user.target" ];
          serviceConfig.ExecStart = "${pkgs.python3}/bin/python ${fixture}";
        };
      };
    };
  };
  testScript = ''
    machine.start()
    machine.wait_for_unit("workstation-tunnel.service", timeout=30)
    machine.wait_until_succeeds("test -f /run/polled", timeout=45)
    metrics = "curl -fsS http://127.0.0.1:8080/metrics"
    machine.wait_until_succeeds(metrics + " | grep -E '^commands_poll_last_successful_timestamp_seconds.* [1-9]'", timeout=15)
    print(machine.succeed(metrics + " | grep -E '^commands_(poll_last|queue|poll_cycles)'"))
    machine.succeed("ss -lnt | grep 127.0.0.1:8080")
    machine.wait_for_unit("nginx.service", timeout=30)
    curl = "curl -fsS --cacert ${pki}/ca.crt --resolve machine:18443:127.0.0.1 "
    url = "https://machine:18443"
    authorized = curl + "--cert ${pki}/scraper.crt --key ${pki}/scraper.key "
    machine.succeed(authorized + url + "/metrics | grep commands_queue_capacity")
    machine.fail(curl + url + "/metrics")
    machine.fail(curl + "--cert ${pki}/writer.crt --key ${pki}/writer.key " + url + "/metrics")
    machine.fail(authorized + "--interface 127.0.0.2 " + url + "/metrics")
    for path in ["/", "/health", "/mcp", "/metrics/other"]:
        machine.fail(authorized + url + path)
    machine.fail("sudo -u zoltar cat /run/credentials/workstation-tunnel.service/runtime-key")
    machine.succeed("systemctl stop workstation-mcp", "curl -fsS http://127.0.0.1:8080/healthz")
    machine.succeed("systemctl start workstation-mcp")
    machine.succeed("systemctl stop workstation-tunnel", "rm /run/polled", "echo second-key > /run/key")
    machine.succeed("systemctl start workstation-tunnel")
    machine.wait_until_succeeds("test -f /run/polled", timeout=30)
    machine.succeed("systemctl kill -s KILL workstation-tunnel")
    machine.wait_until_succeeds("curl -fsS http://127.0.0.1:8080/healthz", timeout=30)
    machine.fail("journalctl -u workstation-tunnel | grep -E 'first-key|second-key'")
  '';
}
