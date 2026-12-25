{
  config,
  fleetInventory,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.host.hardware.storage.hba;
  drives = fleetInventory.disks.${config.networking.hostName}.drives or [ ];
  observabilityEnabled = config.host.observability.enable;
  textfileDir =
    config.host.observability.nodeExporter.textfile.periodicProducers.hba-metrics.directory;
  bayMapFile = (pkgs.formats.json { }).generate "disk-bay-map.json" (
    map (drive: {
      inherit (drive)
        bay
        row
        serial
        model
        ;
      col = drive.column;
    }) (builtins.filter (drive: drive ? bay) drives)
  );
in
{
  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ pkgs.storcli ];

    host.observability.nodeExporter.textfile.periodicProducers = lib.mkIf observabilityEnabled {
      hba-metrics = {
        description = "Export storage-controller metrics for node exporter";
        after = [ "local-fs.target" ];
        command = [
          (lib.getExe pkgs.storage-observability)
          "--bay-map"
          (toString bayMapFile)
          "--output-file"
          "${textfileDir}/hba.prom"
        ];
        interval = "1min";
        onBootSec = "45s";
      };
    };
  };
}
