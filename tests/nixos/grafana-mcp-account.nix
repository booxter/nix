{ inputs, pkgs }:
pkgs.testers.runNixOSTest {
  name = "grafana-mcp-account";
  containers.machine =
    { lib, ... }:
    {
      imports = [
        inputs.apinix.nixosModules.default
        ../../nixos/_mixins/observability/grafana/mcp/account.nix
      ];

      services.grafana = {
        enable = true;
        apinix.provision = {
          administrator = "admin";
          passwordFile = "/run/grafana-password";
        };
        settings = {
          server = {
            http_addr = "127.0.0.1";
            domain = "grafana.home.arpa";
            enforce_domain = true;
            root_url = "https://grafana.home.arpa/";
          };
          security = {
            admin_password = "$__file{/etc/machine-id}";
            secret_key = "$__file{/etc/machine-id}";
          };
          plugins.preinstall_disabled = true;
          analytics.reporting_enabled = false;
          "auth.basic".enabled = false;
        };
      };

      environment.etc."grafana-test.py".source = ./grafana-mcp-account/test.py;
      environment.systemPackages = [ (pkgs.python3.withPackages (ps: [ ps.httpx ])) ];
      systemd.services = {
        grafana.serviceConfig.EnvironmentFile = "-/run/bootstrap";
        apinix-grafana.wantedBy = lib.mkForce [ ];
        grafana-mcp.serviceConfig = {
          Type = "oneshot";
          DynamicUser = true;
          ExecStart = "/run/current-system/sw/bin/python /etc/grafana-test.py";
        };
      };
    };
  testScript = ''
    machine.start()
    machine.succeed(
        "install -m 600 /etc/machine-id /run/grafana-password",
        "echo GF_AUTH_BASIC_ENABLED=true > /run/bootstrap",
        "systemctl restart grafana",
    )
    machine.wait_for_open_port(3000)
    machine.succeed("systemctl start apinix-grafana-setup")

    # Reconcile the Viewer with only the saved Admin token available.
    machine.succeed("rm /run/bootstrap /run/grafana-password", "systemctl restart grafana")
    machine.wait_for_open_port(3000)
    machine.succeed("systemctl start grafana-mcp")
    issued = "/var/lib/apinix-grafana/keys/default.zoltar-home.mcp"
    before = machine.succeed(f"sha256sum {issued}")
    machine.succeed("systemctl start grafana-mcp")
    assert machine.succeed(f"sha256sum {issued}") == before
    assert machine.succeed("apinix-grafana-preview").strip() == "No changes"
  '';
}
