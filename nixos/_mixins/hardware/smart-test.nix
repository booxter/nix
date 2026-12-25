{
  config,
  fleetInventory,
  lib,
  pkgs,
  utils,
  ...
}:
let
  timer = import ../maintenance/timer.nix pkgs;
  slot = config.host.maintenance.schedules.smart-test;
  executable = lib.getExe' pkgs.storage-observability "storage-smart-test";
  metrics = config.host.observability.nodeExporter.textfile.periodicProducers.smart-test-metrics;
  refresh = lib.optional config.host.observability.enable "smart-test-metrics.service";
  window = (pkgs.formats.json { }).generate "smart-test-window.json" (
    import ../maintenance/window.nix lib slot
  );
  tools = pkgs.callPackage ../auto-upgrade/package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
in
{
  config = lib.mkIf config.host.hardware.storage.smart.selfTests.enable {
    assertions = [
      {
        assertion = fleetInventory.disks ? ${config.networking.hostName};
        message = "SMART self-tests require inventoried disks.";
      }
    ];

    host.maintenance = {
      jobs.smart-test = {
        window = "overnight";
        every.weeks = 1;
        durationMinutes = 10;
      };
      guardedUnits = [ "smart-test.service" ];
    };

    # TODO: Revisit upstream self-test logs once they cover NVMe and freshness.
    # https://github.com/prometheus-community/smartctl_exporter/pull/389
    # https://github.com/prometheus-community/smartctl_exporter/pull/269
    host.observability.nodeExporter.textfile.periodicProducers.smart-test-metrics =
      lib.mkIf config.host.observability.enable
        {
          description = "Publish SMART short test results for attached drives";
          interval = "1h";
          onBootSec = "1min";
          command = [
            executable
            "--export"
            "${metrics.directory}/smart-test.prom"
          ];
        };

    systemd = lib.mkMerge [
      (timer "smart-test" slot)
      {
        services.smart-test = {
          description = "Run SMART short self-tests";
          onSuccess = refresh;
          onFailure = refresh;
          serviceConfig = {
            Type = "oneshot";
            TimeoutStartSec = "${toString slot.durationMinutes}min";
            ExecCondition = utils.escapeSystemdExecArgs [
              (lib.getExe tools)
              "check-window"
              "--config"
              window
            ];
            StateDirectory = "smart-test";
            ExecStart = executable;
          };
        };
      }
    ];
  };
}
