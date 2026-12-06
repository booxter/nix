{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "machine-checks";

  nodes.machine = { lib, ... }: {
    imports = [ ../../nixos/_mixins/observability/machine-checks.nix ];
    options.host = {
      observability.enable = lib.mkEnableOption "observability";
      proxmox.guest = lib.mkOption {
        type = lib.types.nullOr lib.types.attrs;
        default = null;
      };
    };
    config = {
      host.observability.enable = true;
      services.prometheus.exporters.node.enable = true;
      environment.systemPackages = [ pkgs.curl ];
    };
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("prometheus-node-exporter.service")
    machine.wait_until_succeeds(
        "curl -fsS localhost:9100/metrics | grep '^node_perf_mce_mce_record{cpu=\"0\"}'",
        timeout=30,
    )
  '';
}
