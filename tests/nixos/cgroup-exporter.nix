{ inputs, pkgs, ... }:
let
  inherit (pkgs) lib;
  inventory = import ../../inventory/observability.nix {
    disks = { };
    inherit lib;
    hosts.machine = {
      platform = "nixos";
      realm = "home";
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "cgroup-exporter";
  node.specialArgs = {
    inherit inputs;
    fleetInventory.observability = inventory;
  };

  nodes.machine =
    { config, ... }:
    {
      imports = [ ../../nixos/_mixins/observability/cgroup.nix ];
      options.host.observability = {
        enable = lib.mkEnableOption "monitoring";
        prometheusEndpoints = lib.mkOption { type = lib.types.attrs; };
      };
      config = {
        host.observability.enable = true;
        services.prometheus = {
          enable = true;
          scrapeConfigs = [
            {
              job_name = "cgroup";
              scrape_interval = "1s";
              scrape_timeout = "1s";
              static_configs = [
                { targets = [ "127.0.0.1:${toString config.services.prometheus.exporters.cgroup.port}" ]; }
              ];
              metric_relabel_configs = inventory.endpoints.machine.cgroup.metricRelabelConfigs;
            }
          ];
        };
        # Use a VM disk so the kernel can charge actual block writes.
        systemd.services.writer = {
          wantedBy = [ "multi-user.target" ];
          script = ''
            dd if=/dev/zero of=/var/lib/test-write bs=1M count=8 conv=fsync
            exec sleep infinity
          '';
        };
      };
    };

  testScript = ''
    import json
    import shlex
    from datetime import timedelta

    machine.start()
    machine.wait_for_unit("writer.service")
    machine.wait_for_unit("prometheus.service")
    machine.wait_for_open_port(9090)

    def query(expression):
        output = machine.succeed(
            "curl -fsSG http://127.0.0.1:9090/api/v1/query --data-urlencode "
            + shlex.quote("query=" + expression)
        )
        return json.loads(output)["data"]["result"]

    def charged_write(_):
        writes = query('cgroup_io_write_bytes_total{cgroup="system.slice/writer.service"}')
        return any(row["metric"]["device"] and float(row["value"][1]) >= 8 * 1024**2 for row in writes)

    retry(charged_write, timeout=timedelta(seconds=60))
    assert query('cgroup_memory_current_bytes{cgroup="system.slice/cgroup-exporter.service"}')
    assert not query('cgroup_memory_current_bytes{cgroup="system.slice"}')
  '';
}
