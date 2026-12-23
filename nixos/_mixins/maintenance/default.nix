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
    type = lib.types.attrsOf lib.types.str;
    description = "Committed local job calendars, checked against fleet constraints in CI.";
  };
  config.host.maintenance.schedules =
    fleetInventory.maintenanceSchedules.${config.networking.hostName} or { };

}
