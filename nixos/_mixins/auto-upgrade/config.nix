{
  config,
  fleetInventory,
  lib,
  pkgs,
  utils,
  ...
}:
let
  autoUpgradeTools = pkgs.callPackage ./package {
    atomicFileWrites = pkgs.atomic-file-writes;
  };
  hostname = config.networking.hostName;
  operationPolicy = import ./policy.nix {
    inherit lib hostname;
    inherit (config.host.autoUpgrade) claims;
  };
  policy = fleetInventory.autoUpgrade.policy;
  # Keep host evaluation local; fleet constraints are checked against this
  # committed schedule by the auto-upgrade CI evaluation.
  schedule =
    fleetInventory.autoUpgrade.schedules.${hostname}
      or (throw "host '${hostname}' has no auto-upgrade schedule in fleet inventory");
  formatClock =
    clock:
    let
      pad = part: if part < 10 then "0${toString part}" else toString part;
    in
    "${pad clock.hour}:${pad clock.minute}";
  randomizedDelay = "${toString policy.randomizedDelayMinutes}min";
  upgradeDirectory = "/run/nixos-upgrade";
  rebootWindow = {
    lower = formatClock policy.allowedWindow.start;
    upper = formatClock policy.allowedWindow.end;
  };
  metricsEnabled = config.host.observability.enable;
  textfileDir = "/var/lib/prometheus-node-exporter-textfile/auto-upgrade";
  toolCommand =
    arguments: utils.escapeSystemdExecArgs ([ (lib.getExe autoUpgradeTools) ] ++ arguments);
  rebootConfig = (pkgs.formats.json { }).generate "reboot-window.json" {
    start = rebootWindow.lower;
    end = rebootWindow.upper;
    guards = maintenanceGuards;
  };
  rebootIfNeeded = toolCommand [
    "reboot-if-needed"
    "--config"
    rebootConfig
    "--shutdown-executable"
    "${config.systemd.package}/bin/shutdown"
  ];
  writeSuccessMetric = toolCommand [
    "write-success-metric"
    "--output"
    "${textfileDir}/nixos-upgrade.prom"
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
  upgradeConditions = map (hold: hold.condition) (lib.filter (hold: hold.scope == "full") holds);
  rebootConditions = map (hold: hold.condition) holds;
  rebootWithUpgrade = schedule.reboot.mode == "with-upgrade";
in
{
  config = lib.mkMerge [
    {
      assertions = [
        {
          assertion = !rebootWithUpgrade || lib.all (hold: hold.scope == "full") holds;
          message = "${hostname}: reboot-only maintenance holds require a separate reboot schedule.";
        }
      ];

      host.maintenance.jobs = operationPolicy.jobs;
      host.autoUpgrade = {
        claims.baseline = {
          switch.cadence = "daily";
          reboot.cadence = "daily";
        };
      };

      system.autoUpgrade = {
        enable = true;
        # The prepended service script selects the revision for both rebuilds.
        flake = "$upgrade_source#${hostname}";
        flags = [
          "-L"
          "--show-trace"
        ];
        dates = schedule.switch;
        randomizedDelaySec = randomizedDelay;
        persistent = false;
        allowReboot = rebootWithUpgrade;
        rebootWindow = if rebootWithUpgrade then rebootWindow else null;
      };

      systemd.services.nixos-upgrade = {
        serviceConfig = {
          RuntimeDirectory = "nixos-upgrade";
          TimeoutStartSec = "12h";
        };
        path = [ pkgs.jq ];
        script = lib.mkBefore ''
          upgrade_source=$(nix flake archive --json --refresh github:booxter/nix | jq -er .path)

          # Root one revision and its patched inputs through both rebuilds and activation GC.
          nix-store --realise "$upgrade_source" --add-root ${upgradeDirectory}/source
          nix-build "$upgrade_source/.tack" -A _patched -o ${upgradeDirectory}/patched
        '';
      };
    }

    (lib.mkIf (maintenanceGuards != [ ]) {
      systemd.services.nixos-upgrade.serviceConfig.ExecStartPre =
        map utils.escapeSystemdExecArgs maintenanceGuards;
    })

    (lib.mkIf (schedule.reboot.mode == "scheduled") {
      systemd.services.nixos-reboot-if-needed = {
        description = "Reboot on schedule if the current NixOS profile needs it";
        # A timer-started job may still be waiting for playback during deployment.
        # Leave that invocation alone; the next timer run uses the new definition.
        restartIfChanged = false;
        stopIfChanged = false;
        serviceConfig = {
          Type = "oneshot";
          ExecCondition = rebootConditions;
          ExecStart = rebootIfNeeded;
          # The helper bounds each guard to this invocation's maintenance window.
          TimeoutStartSec = lib.mkIf (maintenanceGuards != [ ]) "infinity";
        };
      };

      systemd.timers.nixos-reboot-if-needed = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnCalendar = schedule.reboot.calendar;
          RandomizedDelaySec = randomizedDelay;
          Persistent = false;
          Unit = "nixos-reboot-if-needed.service";
        };
      };
    })

    (lib.mkIf (upgradeConditions != [ ]) {
      systemd.services.nixos-upgrade.serviceConfig.ExecCondition = upgradeConditions;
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
        nixos-upgrade.serviceConfig.ExecStartPost = "${writeSuccessMetric}";
      };

      systemd.timers.nixos-reboot-metrics = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnBootSec = "1min";
          OnUnitActiveSec = "5min";
          Unit = "nixos-reboot-metrics.service";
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
