{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  timer = import ../maintenance/timer.nix pkgs;
  slot = config.host.maintenance.schedules.smart-test;
  window = (pkgs.formats.json { }).generate "smart-test-window.json" (
    import ../maintenance/window.nix lib slot
  );
  tools = pkgs.callPackage ../auto-upgrade/package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
in
{
  config = lib.mkIf config.host.hardware.storage.smart.enable {
    host.maintenance = {
      jobs.smart-test = {
        window = "overnight";
        every.weeks = 1;
        durationMinutes = 10;
      };
      guardedUnits = [ "smart-test.service" ];
    };

    systemd = lib.mkMerge [
      (timer "smart-test" slot)
      {
        services.smart-test = {
          description = "Run SMART short self-tests";
          serviceConfig = {
            Type = "oneshot";
            TimeoutStartSec = "${toString slot.durationMinutes}min";
            ExecCondition = utils.escapeSystemdExecArgs [
              (lib.getExe tools)
              "check-window"
              "--config"
              window
            ];
            ExecStart = lib.getExe' pkgs.storage-observability "storage-smart-test";
          };
        };
      }
    ];
  };
}
