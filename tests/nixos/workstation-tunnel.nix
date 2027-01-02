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
in
pkgs.testers.runNixOSTest {
  name = "workstation-tunnel";
  node.specialArgs = { inherit inputs; };
  containers.machine = { lib, ... }: {
    imports = [
      (import ./lib/workstation-observability.nix {
        inherit inputs pki;
        monitor = "127.0.0.1";
      })
    ];
    options.host.workstation.mcpPort = lib.mkOption { default = 8000; };
    config.systemd.services.workstation-mcp.serviceConfig = {
      User = "zoltar";
      ExecStart = "${lib.getExe pkgs.workstation-mcp} --http-port 8000";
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
