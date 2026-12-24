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
          start = lib.mkOption {
            type = submodule {
              options = {
                hour = lib.mkOption { type = ints.between 0 23; };
                minute = lib.mkOption { type = ints.between 0 59; };
                weekday = lib.mkOption {
                  type = nullOr (enum [
                    "Mon"
                    "Tue"
                    "Wed"
                    "Thu"
                    "Fri"
                    "Sat"
                    "Sun"
                  ]);
                  default = null;
                };
                week = lib.mkOption {
                  type = nullOr ints.unsigned;
                  default = null;
                };
              };
            };
            apply =
              start:
              let
                inherit (start) hour minute weekday;
                pad = lib.fixedWidthNumber 2;
                clock = "${pad hour}:${pad minute}";
              in
              start
              // {
                calendar = lib.optionalString (weekday != null) "${weekday} " + clock;
                seconds = (hour * 60 + minute) * 60;
              }
              // lib.optionalAttrs (weekday == null) {
                dailyCron = "${toString minute} ${toString hour} * * *";
              };
          };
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
        && (reservation.start.weekday != null) == (job.every ? weeks)
        && (reservation.start.week != null) == ((job.every.weeks or 1) > 1)
        && (reservation.start.week == null || reservation.start.week < job.every.weeks)
        && job.actions == reservation.actions
        && job.durationMinutes == reservation.durationMinutes
        && job.recoveryMinutes == reservation.recoveryMinutes;
      message = "Stale maintenance reservation for ${config.networking.hostName}.${name}. Run nix run .#maint-update.";
    }
  ) config.host.maintenance.schedules;
}
