{
  config,
  fleetInventory,
  inputs,
  lib,
  pkgs,
  ...
}:
let
  endpoint = fleetInventory.observability.endpoints.${config.networking.hostName}.cgroup;
  exporter = config.services.prometheus.exporters.cgroup;
in
{
  imports = [ (inputs.cgroup-exporter + "/nix/module.nix") ];

  config = lib.mkIf config.host.observability.enable {
    services.prometheus.exporters.cgroup = {
      enable = true;
      package = pkgs.callPackage (inputs.cgroup-exporter + "/nix/package.nix") { };
      listenAddress = "127.0.0.1";
      port = 13233;
    };

    # Kernel accounting files are readable without root privileges.
    systemd.services.cgroup-exporter.serviceConfig = {
      DynamicUser = true;
      ProtectControlGroups = true;
    };
    systemd.settings.Manager.DefaultIOAccounting = true;

    host.observability.prometheusEndpoints.cgroup = {
      inherit (endpoint) port;
      upstream = "http://127.0.0.1:${toString exporter.port}/metrics";
      scrape = {
        inherit (endpoint)
          component
          interval
          jobName
          metricRelabelConfigs
          profile
          ;
      };
    };
  };
}
