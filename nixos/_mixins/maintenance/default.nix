{
  config,
  lib,
  fleetInventory,
  ...
}:
{
  imports = [
    ./guards.nix
    ./jobs.nix
    ./metrics.nix
    ./vacations.nix
  ];

  options.host.maintenance.holds = lib.mkOption {
    type =
      with lib.types;
      attrsOf (submodule {
        options = {
          scope = lib.mkOption {
            type = enum [
              "full"
              "reboot"
            ];
            description = "Hold upgrades and reboots (full), or only reboots (reboot).";
          };
          condition = lib.mkOption {
            type = nonEmptyListOf nonEmptyStr;
            description = ''
              Command checked before maintenance. Exit zero to proceed or 1–254
              to skip this run, following systemd ExecCondition semantics.
            '';
          };
        };
      });
    default = { };
    internal = true;
    description = "Named holds on unattended maintenance.";
  };

  options.host.maintenance.schedules = lib.mkOption {
    readOnly = true;
    type =
      with lib.types;
      attrsOf (submodule {
        options = {
          every = lib.mkOption { type = attrsOf ints.positive; };
          week = lib.mkOption { type = ints.unsigned; };
          start = lib.mkOption { type = nonEmptyStr; };
          durationMinutes = lib.mkOption { type = ints.positive; };
          recoveryMinutes = lib.mkOption { type = ints.unsigned; };
          actions = lib.mkOption { type = nonEmptyListOf nonEmptyStr; };
        };
      });
    description = "Committed local reservations, checked against fleet constraints in CI.";
  };
  config.host.maintenance.schedules =
    fleetInventory.maintenanceSchedules.${config.networking.hostName} or { };

  config.assertions = lib.mapAttrsToList (
    name: reservation:
    let
      job = config.host.maintenance.jobs.${name} or null;
    in
    {
      assertion =
        job != null
        && job.every == reservation.every
        && reservation.week < (job.every.weeks or 1)
        && job.actions == reservation.actions
        && job.durationMinutes == reservation.durationMinutes
        && job.recoveryMinutes == reservation.recoveryMinutes;
      message = "Stale maintenance reservation for ${config.networking.hostName}.${name}. Run nix run .#maint-update.";
    }
  ) config.host.maintenance.schedules;
}
