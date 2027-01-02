{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.workstation;
in
{
  options.host.workstation = {
    tunnelId = lib.mkOption {
      type = lib.types.nullOr (lib.types.strMatching "tunnel_([a-z0-9]{4}_)?[a-z0-9]{32}");
      default = null;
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

  config.systemd.services.workstation-tunnel = lib.mkIf (cfg.tunnelId != null) {
    wantedBy = [ "multi-user.target" ];
    wants = [
      "network-online.target"
      "workstation-mcp.service"
    ];
    after = [
      "network-online.target"
      "workstation-mcp.service"
    ];
    serviceConfig = {
      User = "workstation-tunnel";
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
