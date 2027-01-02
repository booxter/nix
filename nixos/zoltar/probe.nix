{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.zoltar;
  observability = config.host.observability;
  producer = observability.nodeExporter.textfile.periodicProducers.zoltar-probe;
in
{
  host.observability.nodeExporter.textfile.periodicProducers.zoltar-probe =
    lib.mkIf (observability.enable && cfg.tunnelId != null)
      {
        description = "Check local Zoltar tools";
        command = [
          "${pkgs.zoltar-mcp}/bin/zoltar-probe"
          (toString cfg.mcpPort)
          (toString cfg.healthPort)
          "${producer.directory}/zoltar.prom"
        ];
        interval = "1min";
        accuracySec = "5s";
        addressFamilies = [
          "AF_INET"
          "AF_UNIX"
        ];
        after = [ "zoltar-mcp.service" ];
      };
}
