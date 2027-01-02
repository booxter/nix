{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.workstation;
  observability = config.host.observability;
  producer = observability.nodeExporter.textfile.periodicProducers.workstation-probe;
in
{
  host.observability.nodeExporter.textfile.periodicProducers.workstation-probe =
    lib.mkIf (observability.enable && cfg.tunnelId != null)
      {
        description = "Check local workstation tools";
        command = [
          "${pkgs.workstation-mcp}/bin/workstation-probe"
          (toString cfg.mcpPort)
          (toString cfg.healthPort)
          "${producer.directory}/workstation.prom"
        ];
        interval = "1min";
        accuracySec = "5s";
        addressFamilies = [
          "AF_INET"
          "AF_UNIX"
        ];
        after = [ "workstation-mcp.service" ];
      };
}
