{ config, ... }:
let
  inherit (import ../../../inventory/telemetry.nix) tunnel;
in
{
  host.observability.prometheusEndpoints.workstation-tunnel = {
    inherit (tunnel) port path;
    upstream = "http://127.0.0.1:${toString config.host.workstation.healthPort}/metrics";
    scraperAddress = config.host.site.lan.reservations.fana.address;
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
