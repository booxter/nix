{ pkgs, ... }:
let
  inherit (pkgs) lib;
  schedule = import ../../inventory/auto-upgrade.nix;
in
pkgs.testers.runNixOSTest {
  name = "auto-upgrade";

  nodes.machine = {
    imports = [
      ../../nixos/_mixins/auto-upgrade/options.nix
      ../../nixos/_mixins/auto-upgrade/config.nix
      ../../nixos/_mixins/maintenance
    ];

    options.host.observability.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
    };
    options.host.observability.nodeExporter.textfile.directories = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
    };

    config = {
      _module.args.fleetInventory.autoUpgrade = schedule // {
        schedules.machine = schedule.schedules.beast;
      };
      host.maintenance = {
        vacations = lib.mkForce [ ];
        guards.playback = "${pkgs.python3}/bin/python ${./auto-upgrade/guard.py}";
      };
      services.timesyncd.enable = false;
      nix.package = pkgs.nixVersions.stable;

      systemd.services.nixos-reboot-if-needed = {
        environment.GUARD_VERSION = "initial";
        serviceConfig.ExecStart = lib.mkForce "${pkgs.coreutils}/bin/touch /run/reboot-ran";
      };
      systemd.timers.nixos-upgrade.wantedBy = lib.mkForce [ ];
      systemd.timers.nixos-reboot-if-needed.wantedBy = lib.mkForce [ ];

      specialisation.updated.configuration.systemd.services.nixos-reboot-if-needed.environment.GUARD_VERSION =
        lib.mkForce "updated";
    };
  };

  testScript = builtins.readFile ./auto-upgrade/test.py;
}
