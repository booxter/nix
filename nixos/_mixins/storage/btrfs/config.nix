{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  cfg = config.host.storage.btrfs;
  helpers = import ./lib.nix { inherit lib utils; };
  maintenancePackage = pkgs.callPackage ./package { };
  maintenance = lib.getExe maintenancePackage;
  btrfs = lib.getExe pkgs.btrfs-progs;
  hasBtrfs = lib.any (fs: fs.fsType == "btrfs") (lib.attrValues config.fileSystems);
  scrubMountPoints = lib.optionals hasBtrfs config.services.btrfs.autoScrub.fileSystems;
  textfiles = config.host.observability.nodeExporter.textfile;
  inherit (cfg) snapshots;
  command =
    arguments:
    utils.escapeSystemdExecArgs (
      [ maintenance ]
      ++ arguments
      ++ [
        "--btrfs"
        btrfs
      ]
    );
  snapshotUnit = mountPoint: "${helpers.snapshotName mountPoint}-snapshots-dir";
  snapshotUnits = map snapshotUnit (builtins.attrNames snapshots);
in
{
  config = lib.mkMerge [
    {
      assertions = lib.mapAttrsToList (mountPoint: _: {
        assertion = builtins.elem mountPoint scrubMountPoints;
        message = "Btrfs scrub limit requires a scheduled scrub at '${mountPoint}'";
      }) cfg.scrubLimitMiBPerSec;

      systemd.services = lib.mapAttrs' (
        mountPoint: limit:
        lib.nameValuePair "btrfs-scrub@${utils.escapeSystemdPath mountPoint}" {
          overrideStrategy = "asDropin";
          environment.BTRFS_SCRUB_LIMIT = "${toString limit}M";
        }
      ) cfg.scrubLimitMiBPerSec;
    }

    (lib.mkIf (scrubMountPoints != [ ] && config.host.observability.enable) {
      host.observability.nodeExporter.textfile.periodicProducers.btrfs-scrub-metrics = {
        description = "Export Btrfs scrub progress and completion history";
        after = [ "local-fs.target" ];
        onBootSec = "1min";
        interval = "5min";
        command = [
          (lib.getExe' pkgs.storage-observability "storage-btrfs-metrics")
          "--output-file"
          "${textfiles.periodicProducers.btrfs-scrub-metrics.directory}/scrub.prom"
        ]
        ++ scrubMountPoints;
      };
    })

    (lib.mkIf hasBtrfs {
      services.btrfs.autoScrub = {
        enable = true;
        interval = "monthly";
      };

      systemd.services."btrfs-scrub@" = {
        unitConfig.RequiresMountsFor = "%f";
        # Keep %f outside the escaped arguments so systemd expands the mount path.
        serviceConfig.ExecStart = lib.mkForce (command [ "scrub-start-or-resume" ] + " --mount %f");
      };

      # The NixOS unit owns every scrub, including cancellation on stop.
      systemd.services."btrfs-scrub-resume@" = {
        description = "Resume interrupted Btrfs scrub on %f";
        unitConfig.RequiresMountsFor = "%f";
        serviceConfig = {
          Type = "oneshot";
          ExecCondition = command [ "scrub-is-interrupted" ] + " --mount %f";
          ExecStart = "${config.systemd.package}/bin/systemctl start btrfs-scrub@%i.service";
        };
      };

      systemd.timers."btrfs-scrub-resume@".timerConfig.OnBootSec = "5min";
      systemd.targets.timers.wants = map (
        mountPoint: "btrfs-scrub-resume@${utils.escapeSystemdPath mountPoint}.timer"
      ) scrubMountPoints;
    })

    (lib.mkIf (snapshots != { }) {
      services.snapper.configs = lib.mapAttrs' (
        mountPoint: snapshot:
        lib.nameValuePair (helpers.snapshotName mountPoint) {
          SUBVOLUME = mountPoint;
          TIMELINE_CREATE = true;
          TIMELINE_CLEANUP = true;
          TIMELINE_LIMIT_HOURLY = toString snapshot.retention.hourly;
          TIMELINE_LIMIT_DAILY = toString snapshot.retention.daily;
          TIMELINE_LIMIT_WEEKLY = toString snapshot.retention.weekly;
          TIMELINE_LIMIT_MONTHLY = toString snapshot.retention.monthly;
          TIMELINE_LIMIT_YEARLY = toString snapshot.retention.yearly;
        }
      ) snapshots;

      systemd.services = lib.mkMerge [
        (lib.mapAttrs' (
          mountPoint: _:
          let
            unit = snapshotUnit mountPoint;
            mount = helpers.mountUnit mountPoint;
          in
          lib.nameValuePair unit {
            description = "Ensure ${helpers.snapshotsPath mountPoint} exists";
            wantedBy = [ "multi-user.target" ];
            after = [ mount ];
            requires = [ mount ];
            serviceConfig = {
              Type = "oneshot";
              RemainAfterExit = true;
              ExecStart = command [
                "ensure-subvolume"
                "--path"
                (helpers.snapshotsPath mountPoint)
                "--mode"
                "0750"
              ];
            };
          }
        ) snapshots)
        # Both jobs need the mounted volumes and their snapshot subvolumes.
        (lib.genAttrs [ "snapper-timeline" "snapper-cleanup" ] (_: {
          after = map (unit: "${unit}.service") snapshotUnits;
          requires = map (unit: "${unit}.service") snapshotUnits;
        }))
      ];
    })
  ];
}
