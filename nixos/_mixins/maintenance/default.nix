{
  config,
  lib,
  pkgs,
  fleetInventory,
  ...
}:
let
  guards = config.host.maintenance.guards;
  tools = pkgs.callPackage ../auto-upgrade/package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
  guardConfig = (pkgs.formats.json { }).generate "maintenance-guards.json" {
    guards = builtins.attrValues guards;
  };
in
{
  imports = [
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
            type = nonEmptyStr;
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

  options.host.maintenance.guards = lib.mkOption {
    type = with lib.types; attrsOf (nonEmptyListOf nonEmptyStr);
    default = { };
    internal = true;
    description = "Single checks returning 0 when ready, 75 while busy, or another status on failure.";
  };

  # A manual deployment can run while the upgrade service is building.
  # Only the service's own activation inherits its deadline and guard list.
  config.system.preSwitchChecks.maintenance = ''
    if [[ $(</proc/self/cgroup) == */nixos-upgrade.service ]]; then
      ${lib.getExe tools} check-window --config /run/credentials/nixos-upgrade.service/window
    elif [[ $2 == switch ]]; then
      ${lib.getExe tools} wait-for-guards --config ${guardConfig}
    fi
  '';
}
