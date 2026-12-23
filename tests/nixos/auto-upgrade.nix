{ pkgs, ... }:
let
  inherit (pkgs) lib;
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
      host.autoUpgrade.claims.storage.reboot = {
        cadence = "weekly";
        weekday = "Sat";
      };
      _module.args.fleetInventory.maintenanceSchedules.machine = {
        upgrade = "05:15";
        reboot = "Sat 03:30";
      };
      host.maintenance = {
        vacations = lib.mkForce [ ];
        guards.playback = [
          "${pkgs.python3}/bin/python"
          "${./auto-upgrade/guard.py}"
        ];
      };
      services.timesyncd.enable = false;
      nix.package = pkgs.nixVersions.stable;
      # QEMU boots the kernel directly. The test disk has no GRUB embedding area.
      boot.loader.grub.device = lib.mkOverride 5 "nodev";

      # Simulate a build that finishes outside the assigned slot, then
      # use the real rebuild activation path with a local store target.
      systemd.services.nixos-upgrade = {
        environment.GUARD_VERSION = "upgrade";
        script = lib.mkForce ''
          if test -e /run/slow-build; then
            date --set '2026-11-28 05:46:00'
          fi
          exec nixos-rebuild switch --store-path "$(readlink -f /run/current-system)"
        '';
        path = [ pkgs.nixos-rebuild ];
      };

      systemd.services.nixos-reboot-if-needed = {
        environment.GUARD_VERSION = "initial";
      };
      systemd.timers.nixos-upgrade.wantedBy = lib.mkForce [ ];
      systemd.timers.nixos-reboot-if-needed.wantedBy = lib.mkForce [ ];

      specialisation.updated.configuration.systemd.services.nixos-reboot-if-needed.environment.GUARD_VERSION =
        lib.mkForce "updated";
    };
  };

  testScript = builtins.readFile ./auto-upgrade/test.py;
}
