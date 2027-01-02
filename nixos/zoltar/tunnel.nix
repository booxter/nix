{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.zoltar;
  inherit (import ../../inventory/telemetry.nix) tunnel;
in
{
  options.host.zoltar = {
    tunnelId = lib.mkOption {
      type = lib.types.strMatching "tunnel_([a-z0-9]{4}_)?[a-z0-9]{32}";
    };
    runtimeKeyFile = lib.mkOption {
      type = lib.types.strMatching "/run/.+";
      description = "Root-only runtime key supplied to the tunnel via systemd credentials.";
    };
    healthPort = lib.mkOption {
      type = lib.types.port;
      default = 8080;
    };
  };

  config.host.observability.prometheusEndpoints.zoltar-tunnel = {
    inherit (tunnel) port path;
    scraperAddress = config.host.site.lan.reservations.fana.address;
    upstream = "http://127.0.0.1:${toString cfg.healthPort}/metrics";
    scrape = {
      inherit (tunnel)
        jobName
        component
        profile
        metricRelabelConfigs
        ;
    };
  };

  config.systemd.services.zoltar-tunnel = {
    wantedBy = [ "multi-user.target" ];
    wants = [
      "network-online.target"
      "zoltar-mcp.service"
    ];
    after = [
      "network-online.target"
      "zoltar-mcp.service"
    ];
    serviceConfig = {
      User = "zoltar-tunnel";
      LoadCredential = "runtime-key:${cfg.runtimeKeyFile}";
      ExecStart = lib.concatStringsSep " " [
        "${lib.getExe pkgs.tunnel-client} run"
        "--control-plane.tunnel-id ${cfg.tunnelId}"
        "--control-plane.api-key file:%d/runtime-key"
        "--mcp.server-url http://127.0.0.1:${toString cfg.mcpPort}/mcp"
        "--mcp.startup-wait-timeout 15s"
        "--health.listen-addr 127.0.0.1:${toString cfg.healthPort}"
        "--log.format json --log.level warn"
      ];
      Restart = "always";
      RestartSec = 5;
      NoNewPrivileges = true;
      PrivateTmp = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      UMask = "0077";
    };
  };
}
