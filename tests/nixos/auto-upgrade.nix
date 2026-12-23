{ pkgs, ... }:
let
  inherit (pkgs) lib;
  refresh = {
    start = {
      hour = 0;
      minute = 30;
      weekday = "Sat";
      week = 0;
    };
    every.weeks = 2;
    durationMinutes = 150;
    recoveryMinutes = 0;
    actions = [ "jellyfin-language-tags-refresh" ];
  };
in
pkgs.testers.runNixOSTest {
  name = "auto-upgrade";

  nodes.machine = {
    imports = [
      ../../nixos/_mixins/auto-upgrade/options.nix
      ../../nixos/_mixins/auto-upgrade/config.nix
      ../../nixos/_mixins/maintenance
      {
        systemd = import ../../nixos/_mixins/maintenance/timer.nix pkgs "cycle-test" {
          start = {
            calendar = "Mon 00:30";
            week = 0;
          };
          every.weeks = 2;
        };
      }
      ../../nixos/beast/jellyfin/language-tags-refresh.nix
    ];

    options.host.observability.enable = lib.mkOption {
      type = lib.types.bool;
      default = false;
    };
    options.host.observability.nodeExporter.textfile.directories = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
    };
    options.sops.secrets."jellyfin/apiKey".path = lib.mkOption {
      type = lib.types.str;
      default = "${pkgs.writeText "jellyfin-test-key" "fixture"}";
    };

    config = {
      host.autoUpgrade.claims.storage.reboot = {
        cadence = "weekly";
        weekday = "Sat";
      };
      _module.args.fleetInventory.maintenanceSchedules.machine = {
        jellyfin-language-tags-refresh = refresh;
        upgrade = {
          every.days = 1;
          start = {
            hour = 5;
            minute = 15;
          };
          durationMinutes = 30;
          recoveryMinutes = 0;
          actions = [ "upgrade" ];
        };
        reboot = {
          every.weeks = 1;
          start = {
            hour = 5;
            minute = 45;
            weekday = "Sat";
          };
          durationMinutes = 40;
          recoveryMinutes = 5;
          actions = [ "reboot" ];
        };
      };
      host.maintenance = {
        jobs.reboot.durationMinutes = 40;
        vacations = lib.mkForce [
          {
            startDate = "2026-11-27";
            stopDate = "2026-11-27";
          }
        ];
        holds.reboot = {
          scope = "reboot";
          condition = [
            "${pkgs.coreutils}/bin/test"
            "!"
            "-e"
            "/run/reboot-hold"
          ];
        };
        holds.test = {
          scope = "full";
          condition = [
            "${pkgs.coreutils}/bin/test"
            "!"
            "-e"
            "/run/hold"
          ];
        };
        guards.playback = [
          "${pkgs.python3}/bin/python"
          "${./auto-upgrade/guard.py}"
        ];
      };
      systemd.timers.cycle-test-Mon-0030.wantedBy = lib.mkForce [ ];
      systemd.services.cycle-test = {
        environment.TZ = "${pkgs.tzdata}/share/zoneinfo/America/New_York";
        serviceConfig = {
          Type = "oneshot";
          ExecStart = "${pkgs.coreutils}/bin/touch /run/cycle-ran";
        };
      };
      services.timesyncd.enable = false;
      nix.package = pkgs.nixVersions.stable;
      # QEMU boots the kernel directly. The test disk has no GRUB embedding area.
      boot.loader.grub.device = lib.mkOverride 5 "nodev";

      host.autoUpgrade.source = "path:/run/source";
      host.observability.enable = true;
      virtualisation.writableStore = true;
      nix.settings = {
        experimental-features = [
          "flakes"
          "nix-command"
        ];
        substituters = lib.mkForce [ ];
        extra-sandbox-paths = [ "/run/build-gate" ];
      };
      # Expose the VM's specialisation as a local installable without fetching nixpkgs.
      environment.etc."upgrade-flake.nix".text = ''
        {
          outputs = { self }:
            let
              path = builtins.head (builtins.split "\n" (builtins.readFile ./candidate));
            in {
              nixosConfigurations.machine.config.system.build.toplevel =
                builtins.appendContext path { "''${path}" = { path = true; }; };
            };
        }
      '';
      # A distinct derivation per scenario lets the driver pause an actual build.
      environment.etc."upgrade-tack.nix".text = ''
        {
          _patched = builtins.derivation {
            name = "patched-" + builtins.readFile ./scenario;
            system = "${pkgs.stdenv.hostPlatform.system}";
            builder = (builtins.storePath "${pkgs.bash}") + "/bin/bash";
            args = [ "-ec" "
              echo ready > /run/build-gate/ready
              read result < /run/build-gate/release
              test \"$result\" = ok
              echo patched > \"$out\"
            " ];
          };
        }
      '';
      # Keep the real refresh guard and hold the oneshot open without a Jellyfin server.
      systemd.timers.jellyfin-language-tags-refresh-Sat-0030.wantedBy = lib.mkForce [ ];
      systemd.services.jellyfin-language-tags-refresh = {
        requires = lib.mkForce [ ];
        serviceConfig = {
          ExecStart = lib.mkForce "${pkgs.coreutils}/bin/sleep infinity";
        };
      };

      # Change conditions inside activation, before the maintenance check.
      system.preSwitchChecks.admissionRace = ''
        if [[ $2 == switch ]]; then
          if test -e /run/resume-playback; then
            ${pkgs.coreutils}/bin/rm /run/playback-idle
          fi
          if test -e /run/delay-activation; then
            ${pkgs.coreutils}/bin/date --set '2026-11-28 05:46:00'
          fi
        fi
      '';

      systemd.services.nixos-reboot-if-needed = {
        environment.GUARD_VERSION = "initial";
      };
      systemd.timers.nixos-upgrade.wantedBy = lib.mkForce [ ];
      systemd.timers.nixos-reboot-if-needed.wantedBy = lib.mkForce [ ];

      specialisation.updated.configuration.systemd.services.nixos-reboot-if-needed.environment.GUARD_VERSION =
        lib.mkForce "updated";
      specialisation.combined.configuration = {
        host.maintenance.jobs.upgrade.recoveryMinutes = 10;
        _module.args.fleetInventory = lib.mkForce {
          maintenanceSchedules.machine.jellyfin-language-tags-refresh = refresh;
          maintenanceSchedules.machine.upgrade = {
            every.days = 1;
            start = {
              hour = 5;
              minute = 15;
            };
            durationMinutes = 30;
            recoveryMinutes = 10;
            actions = [
              "upgrade"
              "reboot"
            ];
          };
        };
        host.autoUpgrade.claims.storage.reboot = lib.mkForce { };
        host.maintenance.holds.reboot.scope = lib.mkForce "full";
        systemd.services.nixos-reboot-if-needed.enable = false;
        systemd.timers.nixos-reboot-if-needed.enable = false;
      };
    };
  };

  testScript = builtins.readFile ./auto-upgrade/test.py;
}
