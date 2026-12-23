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
  operationPolicy = import ./policy.nix {
    inherit lib hostname;
    inherit (config.host.autoUpgrade) claims requiredHosts availabilityGroups;
  };
  inherit (config.host.maintenance) jobs schedules;
  inherit (operationPolicy) withUpgrade;
  clock =
    calendar: offset:
    let
      parts = lib.splitString ":" (lib.last (lib.splitString " " calendar));
      minute = lib.toIntBase10 (builtins.head parts) * 60 + lib.toIntBase10 (lib.last parts) + offset;
      pad = n: lib.fixedWidthNumber 2 n;
    in
    "${pad (builtins.div minute 60)}:${pad (lib.mod minute 60)}";
  upgradeDirectory = "/run/nixos-upgrade";
  target = "${upgradeDirectory}/target";
  metricsEnabled = config.host.observability.enable;
  textfileDir = "/var/lib/prometheus-node-exporter-textfile/auto-upgrade";
  toolCommand =
    arguments: utils.escapeSystemdExecArgs ([ (lib.getExe autoUpgradeTools) ] ++ arguments);
  windowConfig =
    name:
    let
      calendar = schedules.${name};
    in
    (pkgs.formats.json { }).generate "maintenance-window.json" {
      start = clock calendar 0;
      end = clock calendar jobs.${name}.durationMinutes;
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
  checkWindow = toolCommand [
    "check-window"
    "--config"
    (windowConfig "upgrade")
  ];
  rebootIfNeeded =
    job:
    toolCommand [
      "reboot-if-needed"
      "--config"
      (windowConfig job)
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
  holdCommand = hold: utils.escapeSystemdExecArgs hold.condition;
  upgradeConditions = map holdCommand (lib.filter (hold: hold.scope == "full") holds) ++ [
    checkWindow
  ];
  buildCondition = pkgs.writeShellScript "prepare-upgrade" ''
    set -euo pipefail
    # ExecCondition treats exits 1–254 as a clean skip. A failed build must fail the unit.
    trap 'exit 255' ERR
    source_path=$(${lib.getExe prepareSource} ${lib.escapeShellArg config.system.autoUpgrade.flake} --root ${upgradeDirectory})
    nix build -L --show-trace --out-link ${target} \
      "$source_path#nixosConfigurations.${hostname}.config.system.build.toplevel"
  '';
  rebootConditions = map holdCommand holds;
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

      host.maintenance.jobs = operationPolicy.jobs;
    }
    (lib.mkIf (operationPolicy.jobs ? upgrade) {
      system.autoUpgrade = {
        enable = true;
        upgrade = false;
        flake = lib.mkDefault "github:booxter/nix";
        # Prepare the flake before the final window check. Suppress NixOS's
        # automatic --flake because nixos-rebuild rejects it with --store-path.
        flags = lib.mkForce [
          "--store-path"
          target
        ];
        dates = schedules.upgrade;
        persistent = false;
        # Native allowReboot adds a one-minute delay. Stage the generation and
        # use the same immediate reboot decision as a standalone reboot job.
        operation = if withUpgrade then "boot" else "switch";
      };

      systemd.services.nixos-upgrade.serviceConfig = {
        RuntimeDirectory = "nixos-upgrade";
        TimeoutStartSec = "12h";
        # The slot limits when activation can start. An admitted switch may
        # finish after it closes, while reboots retain their own deadline.
        ExecCondition = upgradeConditions ++ [ "${buildCondition}" ] ++ upgradeConditions;
        ExecStartPost =
          lib.optional metricsEnabled writeSuccessMetric
          ++ lib.optional withUpgrade (rebootIfNeeded "upgrade");
      };

      systemd.services.nixos-upgrade.script = lib.mkIf withUpgrade (
        lib.mkAfter ''
          booted=$(readlink /run/booted-system/{initrd,kernel,kernel-modules})
          built=$(readlink ${target}/{initrd,kernel,kernel-modules})
          if [[ "$booted" == "$built" ]]; then
            ${config.system.build.nixos-rebuild}/bin/nixos-rebuild switch --store-path ${target}
          fi
        ''
      );
    })

    (lib.mkIf (operationPolicy.jobs ? reboot) {
      systemd.services.nixos-reboot-if-needed = {
        description = "Reboot on schedule if the current NixOS profile needs it";
        # A timer-started job may still be waiting for playback during deployment.
        # Leave that invocation alone; the next timer run uses the new definition.
        restartIfChanged = false;
        stopIfChanged = false;
        serviceConfig = {
          Type = "oneshot";
          ExecCondition = rebootConditions;
          ExecStart = rebootIfNeeded "reboot";
          # The helper bounds each guard to this invocation's maintenance window.
          TimeoutStartSec = lib.mkIf (maintenanceGuards != [ ]) "infinity";
        };
      };

      systemd.timers.nixos-reboot-if-needed = {
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnCalendar = schedules.reboot;
          Persistent = false;
          Unit = "nixos-reboot-if-needed.service";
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
