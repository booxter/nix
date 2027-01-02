{ config, lib, ... }:
let
  inherit (import ../../../inventory/telemetry.nix) tunnel;
  scraperAddress = config.host.site.lan.reservations.fana.address;
  node = config.services.prometheus.exporters.node;
in
{
  # Use the same nginx subject and source checks for all three exporters.
  host.observability.nodeExporter = {
    mtls.enable = false;
    listenAddress = "127.0.0.1";
  };
  services.prometheus.exporters.node = {
    port = 9101;
    openFirewall = lib.mkForce false;
  };
  host.observability.prometheusEndpoints.node_exporter = {
    inherit scraperAddress;
    port = 9100;
    upstream = "http://127.0.0.1:${toString node.port}/metrics";
  };
  host.observability.prometheusEndpoints.cgroup = lib.mkIf config.host.observability.enable {
    inherit scraperAddress;
  };
  host.observability.prometheusEndpoints.workstation-tunnel = {
    inherit scraperAddress;
    inherit (tunnel) port path;
    upstream = "http://127.0.0.1:${toString config.host.workstation.healthPort}/metrics";
    scrape = {
      inherit (tunnel)
        jobName
        component
        profile
        metricRelabelConfigs
        ;
    };
  };
}
