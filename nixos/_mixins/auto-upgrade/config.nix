{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  autoUpgradeTools = pkgs.callPackage ./package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
  prepareSource = pkgs.callPackage ../../../apps/prepare-source { nix = config.nix.package; };
  hostname = config.networking.hostName;
  upgradeJobs = import ./policy.nix {
    inherit lib hostname;
    inherit (config.host.autoUpgrade) claims requiredHosts availabilityGroups;
  };
  inherit (config.host.maintenance) jobs schedules;
  withUpgrade = builtins.elem "reboot" (jobs.upgrade.actions or [ ]);
  clock =
    calendar: offset:
    let
      parts = lib.splitString ":" (lib.last (lib.splitString " " calendar));
      minute = lib.toIntBase10 (builtins.head parts) * 60 + lib.toIntBase10 (lib.last parts) + offset;
      pad = n: lib.fixedWidthNumber 2 n;
    in
    "${pad (builtins.div minute 60)}:${pad (lib.mod minute 60)}";
  json = pkgs.formats.json { };
  metricsEnabled = config.host.observability.enable;
  textfileDir = "/var/lib/prometheus-node-exporter-textfile/auto-upgrade";
  toolCommand =
    arguments: utils.escapeSystemdExecArgs ([ (lib.getExe autoUpgradeTools) ] ++ arguments);
  windowConfig =
    name:
    let
      reservation = schedules.${name};
      calendar = reservation.start;
    in
    {
      start = clock calendar 0;
      end = clock calendar reservation.durationMinutes;
      weekday =
        if lib.hasInfix " " calendar then
          {
            Mon = 0;
            Tue = 1;
            Wed = 2;
            Thu = 3;
            Fri = 4;
            Sat = 5;
            Sun = 6;
          }
          .${builtins.substring 0 3 calendar}
        else
          null;
      guards = maintenanceGuards;
    };
  upgradePlan = json.generate "upgrade-plan.json" (
    (windowConfig "upgrade")
    // {
      inherit hostname;
      inherit (config.host.autoUpgrade) source;
      reboot = withUpgrade;
      holds = map (hold: hold.condition) (lib.filter (hold: hold.scope == "full") holds);
      metric = if metricsEnabled then "${textfileDir}/nixos-upgrade.prom" else null;
    }
  );
  rebootIfNeeded = toolCommand [
    "reboot-if-needed"
    "--config"
    (json.generate "maintenance-window.json" (windowConfig "reboot"))
  ];

  writeRebootMetric = toolCommand [
    "write-reboot-metric"
    "--output"
    "${textfileDir}/nixos-reboot.prom"
    "--state"
    "/var/lib/nixos-reboot-metrics/pending-since"
  ];
  maintenanceGuards = builtins.attrValues config.host.maintenance.guards;
  holds = builtins.attrValues config.host.maintenance.holds;
  rebootConditions = map (hold: utils.escapeSystemdExecArgs hold.condition) holds;
in
{
  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = !withUpgrade || lib.all (hold: hold.scope == "full") holds;
          message = "${hostname}: reboot-only maintenance holds require a separate reboot schedule.";
        }
      ];

      host.maintenance.jobs = upgradeJobs;
    }
    (lib.mkIf (upgradeJobs ? upgrade) {
      systemd.services.nixos-upgrade = {
        description = "Upgrade NixOS within the scheduled maintenance window";
        startAt = schedules.upgrade.start;
        after = [ "network-online.target" ];
        wants = [ "network-online.target" ];

        # Activation can change or remove this unit while the upgrade is running.
        restartIfChanged = false;
        unitConfig.X-StopOnRemoval = false;

        environment =
          config.nix.envVars
          // {
            inherit (config.environment.sessionVariables) NIX_PATH;
            HOME = "/root";
          }
          // config.networking.proxy.envVars;

        path = with pkgs; [
          prepareSource
          config.nix.package.out
          config.system.build.nixos-rebuild
          config.programs.ssh.package
          gnutar
          xz.bin
          gzip
          gitMinimal
        ];

        serviceConfig = {
          Type = "oneshot";
          RuntimeDirectory = "nixos-upgrade";
          TimeoutStartSec = "12h";
          ExecStart = toolCommand [
            "upgrade"
            "--config"
            upgradePlan
          ];
        };
      };
    })

    (lib.mkIf (upgradeJobs ? reboot) {
      systemd.services.nixos-reboot-if-needed = {
        description = "Reboot on schedule if the current NixOS profile needs it";
        startAt = schedules.reboot.start;

        # A timer-started job may still be waiting for playback during deployment.
        # Leave that invocation alone; the next timer run uses the new definition.
        restartIfChanged = false;
        serviceConfig = {
          Type = "oneshot";
          ExecCondition = rebootConditions;
          ExecStart = rebootIfNeeded;
        };
      };
    })

    (lib.mkIf metricsEnabled {
      host.observability.nodeExporter.textfile.directories.auto-upgrade = textfileDir;

      systemd.services = {
        nixos-reboot-metrics = {
          description = "Record how long a NixOS reboot has been pending";
          serviceConfig = {
            Type = "oneshot";
            StateDirectory = "nixos-reboot-metrics";
            ExecStart = writeRebootMetric;
          };
        };
      };

      systemd.timers.nixos-reboot-metrics = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnBootSec = "1min";
          OnUnitActiveSec = "5min";
        };
      };

      systemd.tmpfiles.rules = [
        "d ${textfileDir} 0755 root root - -"
        # Preserve the last upgrade result until the next successful upgrade.
        "C- ${textfileDir}/nixos-upgrade.prom 0644 root root - /var/lib/prometheus-node-exporter-textfile/nixos-upgrade.prom"
        "z ${textfileDir}/nixos-upgrade.prom 0644 root root - -"
      ];
    })
  ];
}
