{
  config,
  lib,
  pkgs,
  ...
}:
let
  timer = import ../maintenance/timer.nix pkgs;
in
{
  config = lib.mkIf (config.host.pki.server != null) {
    host.maintenance = {
      jobs.pki-rotate = {
        window = "overnight";
        durationMinutes = 15;
      };
      # Restic includes the local Step CA database.
      jobs.backup.after = [ "pki-rotate" ];
      guardedUnits = [ "pki-rotate.service" ];
    };

    systemd = timer "pki-rotate" config.host.maintenance.schedules.pki-rotate;
  };
}
