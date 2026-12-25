{
  config,
  fleetInventory,
  lib,
  pkgs,
  ...
}:
let
  drives = fleetInventory.disks.${config.networking.hostName}.drives or [ ];
  metricLabels = import ../observability/metric-labels.nix lib;
  driveMetrics =
    drive:
    let
      identity = { inherit (drive) serial model; };
      location = lib.optionalAttrs (drive ? bay) {
        inherit (drive) bay;
        bay_row = drive.row;
        bay_col = drive.column;
      };
      # Match node_disk_info for presence and smartctl_device for endurance.
      smartLabels = metricLabels {
        serial_number = drive.serial;
        model_name = drive.model;
      };
      rating = drive.enduranceTB * 1000000000000;
      daily = builtins.div rating (365 * drive.lifetimeYears);
    in
    ''
      host_observability_disk_expected_info{${metricLabels (identity // location)}} 1
    ''
    + lib.optionalString (drive ? enduranceTB) ''
      host_observability_disk_rated_bytes{${smartLabels}} ${toString rating}
      host_observability_disk_daily_write_budget_bytes{${smartLabels}} ${toString daily}
    '';

  # Expectations must survive the disappearance of the corresponding device.
  directory = pkgs.writeTextDir "disks.prom" (lib.concatMapStrings driveMetrics drives);
in
{
  config = lib.mkIf (config.host.observability.enable && drives != [ ]) {
    host.observability.nodeExporter.textfile.directories.disks = toString directory;
  };
}
