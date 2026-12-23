{ config, lib, ... }:
let
  inherit (config.host.maintenance) schedules;
  escape = lib.replaceStrings [ "\\" "\"" "\n" ] [ "\\\\" "\\\"" "\\n" ];
in
{
  config = lib.mkIf (schedules != { }) {
    host.observability.nodeExporter.textfile.directories.maintenance = "/etc/maintenance-metrics";
    environment.etc."maintenance-metrics/plan.prom".text = ''
      # HELP nixos_maintenance_planned_duration_seconds Execution budget excluding recovery time.
      # TYPE nixos_maintenance_planned_duration_seconds gauge
    ''
    + lib.concatStrings (
      lib.mapAttrsToList (name: slot: ''
        nixos_maintenance_planned_duration_seconds{maintenance_job="${escape name}"} ${
          toString (60 * slot.durationMinutes)
        }
      '') schedules
    );
  };
}
